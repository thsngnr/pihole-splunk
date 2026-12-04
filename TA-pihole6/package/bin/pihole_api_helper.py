import json
import logging
import os
import re
import time

import import_declare_test  # noqa: F401  (sets sys.path for bundled libs)
from solnlib import conf_manager, log
from splunklib import modularinput as smi

from pihole_client import PiholeAuthError, PiholeClient, PiholeError

ADDON_NAME = "TA-pihole6"
CONF_PREFIX = "ta_pihole6"

# endpoint key -> list of (api path, sourcetype, mode)
#   mode "single": one event for the whole response
#   mode "<key>":  one event per item of response[<key>]
ENDPOINTS = {
    "summary": [("stats/summary", "pihole:api:summary", "single")],
    "upstreams": [("stats/upstreams", "pihole:api:upstreams", "upstreams")],
    "system": [
        ("info/system", "pihole:api:system", "single"),
        ("info/ftl", "pihole:api:system", "single"),
        ("info/sensors", "pihole:api:system", "single"),
        ("info/database", "pihole:api:system", "single"),
    ],
    "info": [
        ("info/version", "pihole:api:info", "single"),
        ("info/host", "pihole:api:info", "single"),
    ],
    "messages": [("info/messages", "pihole:api:message", "messages")],
    "lists": [("lists", "pihole:api:list", "lists")],
    "domains": [("domains", "pihole:api:domain", "domains")],
    "groups": [("groups", "pihole:api:group", "groups")],
    "clients": [("clients", "pihole:api:client", "clients")],
    "dhcp": [("dhcp/leases", "pihole:api:dhcp", "leases")],
    "devices": [("network/devices", "pihole:api:device", "devices")],
    "blocking": [("dns/blocking", "pihole:api:blocking", "single")],
}
DROP_KEYS = ("took",)
IN_PROGRESS_GRACE = 120.0  # seconds a query may stay IN_PROGRESS before it is collected anyway
# FTL keeps only the last 24 hours of queries in memory. Older ranges (catch-up
# after a Splunk or network outage) are read from the long-term database with
# disk=true, at most CATCHUP_WINDOW seconds per run to bound memory use.
MEMORY_WINDOW = 23 * 3600.0
CATCHUP_WINDOW = 6 * 3600.0


class SplunkdUnavailable(Exception):
    """splunkd (settings / credentials) could not be reached."""


def logger_for_input(input_name: str) -> logging.Logger:
    return log.Logs().get_logger("{}_{}".format(ADDON_NAME.lower(), input_name))


def get_account(session_key: str, account_name: str) -> dict:
    cfm = conf_manager.ConfManager(
        session_key,
        ADDON_NAME,
        realm="__REST_CREDENTIAL__#{}#configs/conf-{}_account".format(ADDON_NAME, CONF_PREFIX),
    )
    return cfm.get_conf("{}_account".format(CONF_PREFIX)).get(account_name)


def _bool(v) -> bool:
    return str(v).strip().lower() in ("1", "true", "yes", "t", "y")


def _num(v, default):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- checkpoint
class Checkpoint:
    def __init__(self, directory: str, name: str):
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", name)
        self.path = os.path.join(directory, "pihole_api_{}.json".format(safe))
        self.data = {}
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                self.data = json.load(f)
        except (OSError, ValueError):
            self.data = {}

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f)
        os.replace(tmp, self.path)


# ---------------------------------------------------------------- collectors
def _clean(obj):
    """Drop JSON nulls so they are not indexed as the string "null"."""
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [_clean(v) for v in obj if v is not None]
    return obj


def _write(event_writer, payload, sourcetype, index, host, source, event_time=None):
    event_writer.write_event(
        smi.Event(
            data=json.dumps(_clean(payload), ensure_ascii=False, default=str, separators=(",", ":")),
            time="{:.6f}".format(event_time if event_time is not None else time.time()),
            index=index,
            host=host,
            source=source,
            sourcetype=sourcetype,
        )
    )


def collect_queries(client, ckpt, input_item, event_writer, host, source, logger):
    now = time.time()
    lag = _num(input_item.get("lag"), 10.0)
    backfill = _num(input_item.get("backfill"), 3600.0)
    page_size = int(_num(input_item.get("page_size"), 1000))
    until_ts = now - lag

    last_time = ckpt.data.get("last_time")
    last_ids = set(ckpt.data.get("last_ids") or [])
    from_ts = float(last_time) if last_time is not None else now - backfill
    if until_ts <= from_ts:
        return 0

    memory_from = now - MEMORY_WINDOW
    window_end = until_ts
    if from_ts < memory_from:
        # catch-up: the range is older than FTL's in-memory history
        disk_until = min(memory_from, from_ts + CATCHUP_WINDOW)
        logger.info(
            "action=catch_up from=%.3f until=%.3f source=database", from_ts, disk_until
        )
        queries = client.queries(from_ts, disk_until, page_size=page_size, disk=True)
        window_end = disk_until
        if disk_until >= memory_from:
            queries += client.queries(memory_from, until_ts, page_size=page_size)
            window_end = until_ts
        uniq = {}
        for q in queries:
            uniq.setdefault(q.get("id"), q)
        queries = sorted(uniq.values(), key=lambda q: (q.get("time") or 0, q.get("id") or 0))
    else:
        queries = client.queries(from_ts, until_ts, page_size=page_size)
    written = 0
    max_time = from_ts
    max_ids = set(last_ids)
    for q in queries:
        t = q.get("time")
        if t is None:
            continue
        if last_time is not None and (t < last_time or (t == last_time and q.get("id") in last_ids)):
            continue
        if q.get("status") == "IN_PROGRESS" and t > until_ts - IN_PROGRESS_GRACE:
            # reply still pending: stop here and pick it up next run. Queries
            # that never get a reply stay IN_PROGRESS forever, so older ones
            # are written as they are.
            break
        _write(event_writer, q, "pihole:api:query", input_item.get("index"), host, source, t)
        written += 1
        if t > max_time:
            max_time = t
            max_ids = {q.get("id")}
        elif t == max_time:
            max_ids.add(q.get("id"))
    if written:
        ckpt.data["last_time"] = max_time
        ckpt.data["last_ids"] = sorted(i for i in max_ids if i is not None)
        ckpt.save()
    elif last_time is None or window_end < until_ts:
        # nothing in this (catch-up) window: move on to the next one
        ckpt.data["last_time"] = window_end
        ckpt.data["last_ids"] = []
        ckpt.save()
    return written


def collect_endpoint(client, key, ckpt, input_item, event_writer, host, source, logger):
    written = 0
    for path, sourcetype, mode in ENDPOINTS[key]:
        params = None
        if path == "network/devices":
            params = {"max_devices": 10000, "max_addresses": 25}
        try:
            res = client.get(path, params)
        except PiholeAuthError:
            raise
        except PiholeError as e:
            logger.warning("Skipping /api/%s: %s", path, e)
            continue
        if not isinstance(res, dict):
            continue
        for k in DROP_KEYS:
            res.pop(k, None)
        src = "{}/api/{}".format(source, path)
        if mode == "single":
            res["endpoint"] = path
            _write(event_writer, res, sourcetype, input_item.get("index"), host, src)
            written += 1
            continue
        items = res.get(mode) or []
        if key == "messages":
            seen = set(ckpt.data.get("message_keys") or [])
            current = set()
            for item in items:
                mkey = "{}|{}".format(item.get("id"), item.get("timestamp"))
                current.add(mkey)
                if mkey in seen:
                    continue
                item["endpoint"] = path
                _write(event_writer, item, sourcetype, input_item.get("index"), host, src,
                       item.get("timestamp") or None)
                written += 1
            ckpt.data["message_keys"] = sorted(current)
            ckpt.save()
            continue
        extra = {k: v for k, v in res.items() if k != mode and not isinstance(v, (list, dict))}
        for item in items:
            if not isinstance(item, dict):
                item = {"value": item}
            item.update({k: v for k, v in extra.items() if k not in item})
            item["endpoint"] = path
            _write(event_writer, item, sourcetype, input_item.get("index"), host, src)
            written += 1
    return written


# ---------------------------------------------------------------- UCC hooks
def validate_input(definition: smi.ValidationDefinition):
    return


def stream_events(inputs: smi.InputDefinition, event_writer: smi.EventWriter):
    checkpoint_dir = inputs.metadata.get("checkpoint_dir")
    session_key = inputs.metadata["session_key"]
    for input_name, input_item in inputs.inputs.items():
        normalized_input_name = input_name.split("/")[-1]
        logger = logger_for_input(normalized_input_name)
        account_name = input_item.get("account")
        try:
            try:
                log_level = conf_manager.get_log_level(
                    logger=logger,
                    session_key=session_key,
                    app_name=ADDON_NAME,
                    conf_name="{}_settings".format(CONF_PREFIX),
                )
                logger.setLevel(log_level)
                log.modular_input_start(logger, normalized_input_name)
                account = get_account(session_key, account_name)
            except Exception as e:  # splunkd down, restarting or session expired
                raise SplunkdUnavailable("{}: {}".format(type(e).__name__, str(e)[:300])) from e
            client = PiholeClient(
                account.get("url"),
                password=account.get("password"),
                verify_ssl=_bool(account.get("verify_ssl")),
                timeout=_num(account.get("timeout"), 30),
            )
            host = (account.get("splunk_host") or "").strip() or client.hostname
            source = client.base
            endpoints = [e for e in re.split(r"[|,\s]+", input_item.get("endpoints") or "queries") if e]
            ckpt = Checkpoint(checkpoint_dir, normalized_input_name)

            with client:
                for key in endpoints:
                    if key == "queries":
                        n = collect_queries(client, ckpt, input_item, event_writer, host, source, logger)
                        st = "pihole:api:query"
                    elif key in ENDPOINTS:
                        n = collect_endpoint(client, key, ckpt, input_item, event_writer, host, source, logger)
                        st = ENDPOINTS[key][0][1]
                    else:
                        logger.warning("Unknown endpoint '%s' ignored", key)
                        continue
                    log.events_ingested(
                        logger,
                        input_name,
                        st,
                        n,
                        input_item.get("index"),
                        account=account_name,
                    )
            log.modular_input_end(logger, normalized_input_name)
        except SplunkdUnavailable as e:
            # Not a Pi-hole problem: log one line, the traceback only at DEBUG.
            logger.warning(
                'exc_l="splunkd_unavailable" Could not read add-on settings from splunkd for %s, '
                "will retry next interval: %s", normalized_input_name, e,
            )
            logger.debug("splunkd error details", exc_info=e.__cause__ or e)
        except PiholeError as e:
            logger.error(
                'exc_l="pihole_api_error" Pi-hole API error while collecting %s (account=%s): %s',
                normalized_input_name, account_name, e,
            )
            logger.debug("Pi-hole API error details", exc_info=e)
        except Exception as e:
            log.log_exception(
                logger,
                e,
                "pihole_input_error",
                msg_before="Exception raised while collecting Pi-hole data for {}: ".format(normalized_input_name),
            )
