"""Minimal Pi-hole v6 REST API client (standard library only).

Pi-hole v6 (FTL v6+) exposes a REST API under /api. Authentication is done
with POST /api/auth which returns a session id (SID). The SID is sent in the
X-FTL-SID header. Sessions are limited (webserver.api.max_sessions, default
16), so every collection run logs out again when it is done.
"""

import json
import ssl
import urllib.error
import urllib.parse
import urllib.request


class PiholeError(Exception):
    pass


class PiholeAuthError(PiholeError):
    pass


class PiholeClient:
    def __init__(self, url, password=None, verify_ssl=False, timeout=30,
                 user_agent="TA-pihole6"):
        self.base = url.rstrip("/")
        if self.base.endswith("/admin"):
            self.base = self.base[: -len("/admin")]
        if self.base.endswith("/api"):
            self.base = self.base[: -len("/api")]
        self.password = password or ""
        self.timeout = float(timeout or 30)
        self.user_agent = user_agent
        self.sid = None
        if self.base.startswith("https") and not verify_ssl:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            self._ctx = ctx
        else:
            self._ctx = ssl.create_default_context() if self.base.startswith("https") else None

    @property
    def hostname(self):
        return urllib.parse.urlparse(self.base).hostname

    # ------------------------------------------------------------------ http
    def _request(self, method, path, params=None, body=None, auth=True):
        url = "{}/api/{}".format(self.base, path.lstrip("/"))
        if params:
            clean = {k: v for k, v in params.items() if v is not None}
            if clean:
                url += "?" + urllib.parse.urlencode(clean)
        data = None
        headers = {"Accept": "application/json", "User-Agent": self.user_agent}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if auth and self.sid:
            headers["X-FTL-SID"] = self.sid
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self._ctx) as resp:
                raw = resp.read()
                status = resp.status
        except urllib.error.HTTPError as e:
            raw = e.read()
            status = e.code
        except urllib.error.URLError as e:
            raise PiholeError("Cannot reach {}: {}".format(url.split("?")[0], e.reason))
        except OSError as e:  # socket timeout, connection reset
            raise PiholeError("Cannot reach {}: {}".format(url.split("?")[0], e))
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            payload = {"raw": raw[:500].decode("utf-8", "replace")}
        if status == 401:
            raise PiholeAuthError("Unauthorized for /api/{} ({})".format(path, _err(payload)))
        if status >= 400:
            raise PiholeError("HTTP {} for /api/{}: {}".format(status, path, _err(payload)))
        return payload

    # ------------------------------------------------------------------ auth
    def login(self):
        """Open a session. Returns True if a session (or no auth) is in place."""
        try:
            state = self._request("GET", "auth", auth=False)
        except PiholeAuthError:
            state = {}  # 401: a password is required
        session = state.get("session", {}) if isinstance(state, dict) else {}
        if session.get("valid") and not session.get("sid"):
            # Pi-hole without password: API is open
            self.sid = None
            return True
        if not self.password:
            raise PiholeAuthError("Pi-hole requires a password but none is configured")
        res = self._request("POST", "auth", body={"password": self.password}, auth=False)
        session = res.get("session", {})
        if not session.get("valid"):
            raise PiholeAuthError("Login failed: {}".format(session.get("message")))
        self.sid = session.get("sid")
        return True

    def logout(self):
        if not self.sid:
            return
        try:
            self._request("DELETE", "auth")
        except PiholeError:
            pass
        finally:
            self.sid = None

    def __enter__(self):
        self.login()
        return self

    def __exit__(self, *exc):
        self.logout()
        return False

    # ------------------------------------------------------------------ api
    def get(self, path, params=None):
        return self._request("GET", path, params=params)

    def queries(self, from_ts, until_ts, page_size=1000, max_pages=1000, disk=False):
        """Return all queries with from_ts <= time <= until_ts, oldest first.

        The API returns newest first and paginates with a fixed cursor plus
        an offset (start)."""
        out = []
        cursor = None
        start = 0
        for _ in range(max_pages):
            params = {
                "from": "{:.6f}".format(from_ts),
                "until": "{:.6f}".format(until_ts),
                "length": int(page_size),
                "start": start,
            }
            if disk:
                params["disk"] = "true"
            if cursor is not None:
                params["cursor"] = cursor
            res = self.get("queries", params)
            batch = res.get("queries") or []
            if cursor is None:
                cursor = res.get("cursor")
            out.extend(batch)
            if len(batch) < int(page_size) or cursor is None:
                break
            start += len(batch)
        out.sort(key=lambda q: (q.get("time") or 0, q.get("id") or 0))
        return out


def _err(payload):
    if isinstance(payload, dict):
        err = payload.get("error")
        if isinstance(err, dict):
            return "{}: {}".format(err.get("key"), err.get("message"))
        session = payload.get("session")
        if isinstance(session, dict) and session.get("message"):
            return session.get("message")
    return str(payload)[:200]
