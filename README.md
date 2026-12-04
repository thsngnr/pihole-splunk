# Pi-hole v6 for Splunk

Two packages for **Pi-hole v6** (Core v6, FTL v6+, REST API under `/api`) on **Splunk Enterprise / Cloud 10.2 and later**:

| Package | Folder | Install on |
|---|---|---|
| **TA-pihole6** – Pi-hole Technology Add-on for Splunk | `TA-pihole6/` (UCC source) | Search heads, indexers, heavy forwarders. Universal forwarder on the Pi-hole host for the log files. |
| **pihole6_app** – Pi-hole Insights for Splunk | `pihole6_app/` | Search heads |

Download: [Pi-hole Technology Add-on for Splunk](https://splunkbase.splunk.com/app/10390) and
[Pi-hole Insights for Splunk](https://splunkbase.splunk.com/app/10391) on Splunkbase, or the packages attached to the
[GitHub releases](../../releases). Built packages are written to `dist/` (not tracked in git).

![Overview dashboard](assets/screenshots/app/1_overview.jpg)

The design follows the Pi-hole v5 add-on / app by Zach Christensen (Splunkbase 4505 / 4506), which no longer
works with Pi-hole v6 (the PHP API and `api_token` are gone, log paths and formats changed).

## What is collected

### 1. REST API (modular input, recommended)

The add-on logs in with an **application password** (`POST /api/auth`), reads the endpoints and logs out again
(`DELETE /api/auth`) on every run, so it never leaks API sessions (Pi-hole allows 16 by default).

| Data | API endpoint | Sourcetype | CIM |
|---|---|---|---|
| DNS queries (one complete event per query: client, status, reply, upstream, DNSSEC, response time) | `/api/queries` | `pihole:api:query` | Network_Resolution.DNS |
| Statistics summary | `/api/stats/summary` | `pihole:api:summary` | |
| Upstreams | `/api/stats/upstreams` | `pihole:api:upstreams` | |
| System, FTL, sensors, database | `/api/info/{system,ftl,sensors,database}` | `pihole:api:system` | |
| Versions, host | `/api/info/{version,host}` | `pihole:api:info` | |
| Diagnosis messages (only new ones) | `/api/info/messages` | `pihole:api:message` | |
| Lists, domains/regex, groups, clients | `/api/{lists,domains,groups,clients}` | `pihole:api:{list,domain,group,client}` | |
| DHCP leases | `/api/dhcp/leases` | `pihole:api:dhcp` | |
| Network table | `/api/network/devices` | `pihole:api:device` | |
| Blocking status | `/api/dns/blocking` | `pihole:api:blocking` | |

Queries are read incrementally with a checkpoint (timestamp + query ids), with a configurable *settle delay* so
that only queries whose reply is complete are collected.

### 2. Log files (Universal Forwarder on the Pi-hole host)

| File | Sourcetype | CIM |
|---|---|---|
| `/var/log/pihole/pihole.log` (dnsmasq) | `pihole:dns` | Network_Resolution.DNS |
| DHCP lines of `pihole.log` (`dnsmasq-dhcp[...]`) | `pihole:dhcp` (routed at index time) | Network_Sessions.DHCP |
| `/var/log/pihole/FTL.log` | `pihole:ftl` | |
| `/var/log/pihole/webserver.log` | `pihole:webserver` | |

Data indexed with the old v5 sourcetype `pihole` is renamed to `pihole:dns` / `pihole:dhcp` automatically.

**Use the API for queries and the log files for FTL/web server logs**, or the other way round, not both for
queries – both sources describe the same queries. The dnsmasq log writes several lines per query
(query / forwarded / reply). Enable the extra format on Pi-hole so that every line carries the query id
(`transaction_id`) and all lines except upstream replies carry the client (`src_ip`, `src_port`):

```bash
sudo pihole-FTL --config misc.extraLogging true
```

## CIM mapping (Network_Resolution.DNS)

| CIM field | `pihole:api:query` | `pihole:dns` |
|---|---|---|
| `query` | `domain` | domain in the line |
| `record_type` | `type` | `query[TYPE]` |
| `src`, `src_ip` | `client.ip` | `from <ip>` / extra-log client |
| `src_name` (extra) | `client.name` | |
| `dest`, `dvc` | Pi-hole host | Pi-hole host |
| `message_type` | `Query` + `Response` (multivalue) once a reply exists, else `Query` | `Query` / `Response` |
| `query_type` | `Query` | `Query` |
| `reply_code` / `reply_code_id` | from `reply.type` (NXDOMAIN→NXDomain/3, SERVFAIL→ServFail/2, REFUSED→Refused/5, NOTIMP→NotImp/4, else NoError/0) | from the answer |
| `answer` | – (not exposed by the API) | answer in the line |
| `response_time`, `duration` | `reply.time` (seconds) | – |
| `transaction_id` | query `id` | query id (extra logging) |
| `vendor_product` | `Pi-hole` | `Pi-hole` |
| `action` (extra) | `blocked` / `allowed` from `status` | from the line |
| `cached` (extra) | `true` for CACHE / CACHE_STALE | `cached`, `cached-stale` |

Additional fields: `pihole_status`, `pihole_status_description`, `pihole_block_reason`, `reply_type`, `reply_type_description`,
`dnssec_status`, `upstream`, `upstream_ip`, `upstream_port`, `blocked_cname`, `list_id`, `ede_code`,
`ede_text`, `pihole_query_count`, `pihole_blocked_count`.

`list_id` is translated: negative values are gravity matches (`adlist_id = -list_id - 2`, joins to
`/api/lists` ids), positive values are allow/deny domain or regex ids (`domainlist_id`).

## DHCP (CIM Network_Sessions.DHCP)

Pi-hole's DHCP server (dnsmasq) logs to `pihole.log` as `dnsmasq-dhcp[pid]`. These lines are routed to
`pihole:dhcp` at index time and tagged `network session dhcp` (+ `start` for DHCPACK/DHCPREPLY with a
hostname-only trailer, `end` for DHCPRELEASE).

| Line | Fields |
|---|---|
| `DHCPDISCOVER/OFFER/REQUEST/ACK/NAK/DECLINE/RELEASE/INFORM(eth0) <ip> <mac> [host or reason]` | `signature`, `interface`, `dest_ip`, `dest_mac`, `dest_nt_host` (ACK/OFFER), `reason` (NAK, "no address available"), `action` |
| DHCPv6 `DHCPSOLICIT/ADVERTISE/REQUEST/REPLY(eth0) [<ip6>] <duid> [host]` | `duid`, `dest_ip`, `dhcp_version=6` |
| `DHCP, IP range A -- B, lease time 1d` | `lease_scope`, `lease_time`, `lease_duration` (seconds) |
| `dhcp.logging = true` detail lines (`<xid> vendor class:`, `client provides name:`, `available DHCP range:`, `sent ... option: 51 lease-time`) | `transaction_id`, `vendor_class`, `client_provided_name`, `lease_scope`, `lease_duration` |
| `not giving name X to the DHCP lease of IP ...`, `DHCP packet received on IF which has no address` | `conflict_name`, `conflict_ip`, `bad_interface` |

Enable verbose DHCP logging on the Pi-hole for vendor class / lease details per transaction:
`sudo pihole-FTL --config dhcp.logging true`.

`TA-pihole6/tools/gen_dhcp_samples.py` generates a realistic 24-hour DHCP log (DHCPv4 + v6, log-dhcp
details, NAK / DECLINE / pool exhausted / name conflict) for testing; a generated file is in
`TA-pihole6/samples/pihole_dhcp.log`. API DHCP leases (`pihole:api:dhcp`) are a snapshot and are not tagged
for CIM, to avoid counting each lease on every poll.

**Time zone:** dnsmasq writes syslog timestamps without zone. A universal forwarder sends its own zone; if
you index the file elsewhere, set `TZ` for the source in props.conf (Pi-hole containers usually log in UTC).

## Enterprise Security / ESCU

The DNS correlation searches of ES and ESCU were tested against this add-on: see
[docs/ES_ESCU_COMPATIBILITY.md](docs/ES_ESCU_COMPATIBILITY.md).

## Installation

**Step-by-step guide (Pi-hole expert mode, app password, forwarder, CIM, troubleshooting): [docs/INSTALLATION.md](docs/INSTALLATION.md).** Short version:

1. Create an index, e.g. `pihole`.
2. Install **TA-pihole6** on search heads, indexers and heavy forwarders (and on the UF if you collect files).
3. Install **pihole6_app** on the search heads. It needs the Splunk Common Information Model add-on only for the
   *Data & CIM Check* page.
4. Pi-hole: *Settings → Web interface / API → Configure app password* (expert mode). Copy the password.
5. In the add-on: *Configuration → Pi-hole Servers → Add* (URL like `https://pi.hole`, app password, verify TLS
   off for the default self-signed certificate).
6. *Inputs → Create New Input*, for example
   * `pihole_queries`: data = DNS queries, interval 60, index `pihole`
   * `pihole_state`: data = everything else, interval 300, index `pihole`
7. Optional – UF on the Pi-hole host: copy the `[monitor://...]` stanzas from
   `TA-pihole6/default/inputs.conf` to `local/inputs.conf`, set `disabled = 0` and `index = pihole`.
   The forwarder user needs read access to `/var/log/pihole` (`usermod -aG pihole splunkfwd`).
8. In the app, change the macro `pihole_index` if you do not use `index=pihole`. If you only collect log files,
   set `pihole_dns` to `` `pihole_index` sourcetype=pihole:dns ``.
9. Add the index to the CIM `cim_Network_Resolution_indexes` / `cim_Network_Sessions_indexes` macros (or the
   CIM setup page) and, if you want, accelerate the data models and set `pihole_summariesonly` to
   `summariesonly=true`.

## App content

Dashboards (Dashboard Studio): **Overview**, **Query Explorer**, **Client Activity**, **Server Health**,
**Lists & Filters** (including blocks per list / regex), **DHCP & Devices**, **Data & CIM Check**.

Saved searches (disabled by default): *Client Lookup – Gen* (builds `pihole_client_lookup` from DHCP leases, the
network table and query client names), *Blocking Disabled*, *Diagnosis Messages*, *Gravity Not Updated*,
*FTL Errors*, *Query Data Gap* (no DNS query events from the API input for more than 10 minutes).

## Release notes

**1.1.0**

* Add-on: after an outage the query input catches up from Pi-hole's long-term database
  (`/api/queries?disk=true`) instead of only the last 24 hours held in memory, in 6-hour steps per run.
* Add-on: splunkd errors (restart, expired session) are logged as one `splunkd_unavailable` warning instead
  of a full traceback tagged `pihole_api_error`; Pi-hole API errors are one line, tracebacks only at DEBUG.
* Add-on: JSON `null` values are no longer indexed as the string "null".
* Add-on: new field `pihole_status_effective` (`ANSWERED` for queries FTL leaves `IN_PROGRESS` after a reply).
* App: Data & CIM Check shows data freshness per sourcetype; new *Query Data Gap* alert (disabled by default).
* App: Query Explorer no longer sorts every event; FTL log and DHCP panels explain which input they need.

## Building

```bash
uv venv --python 3.13 .venv && uv pip install --python .venv/bin/python splunk-add-on-ucc-framework pip
PATH=.venv/bin:$PATH ./build.sh 1.1.0
```

`build.sh` builds the add-on with UCC, generates the dashboards and writes both packages to `dist/` without
macOS metadata files (`._*`), which Splunkbase rejects.

The add-on runs on the **Python 3.13** runtime that ships with Splunk 10.2 and later (`python.required = 3.13`
on the modular input and the REST handlers) and bundles Splunk SDK for Python 3.x, which needs Python 3.13.
Build it with a Python 3.13 environment so that pip resolves the same packages. `solnlib` is pinned to 6.x on
purpose: 7.x and later pull in `grpcio` / OpenTelemetry with native binaries, which would tie the package to one
OS and Python version. Everything bundled is pure Python.
