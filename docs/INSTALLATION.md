# Installation Guide – Pi-hole Technology Add-on and App for Splunk

This guide covers **TA-pihole6** (Pi-hole Technology Add-on for Splunk) and **pihole6_app** (Pi-hole Insights for Splunk)
on Splunk Enterprise / Splunk Cloud Platform **10.2 or later** with **Pi-hole v6** (Core v6.x, FTL v6.x).

Contents

1. [Requirements](#1-requirements)
2. [Plan the deployment](#2-plan-the-deployment)
3. [Prepare Pi-hole: create an app password (expert mode)](#3-prepare-pi-hole-create-an-app-password-expert-mode)
4. [Prepare Pi-hole: logging options](#4-prepare-pi-hole-logging-options)
5. [Prepare Splunk: index](#5-prepare-splunk-index)
6. [Install the add-on and the app](#6-install-the-add-on-and-the-app)
7. [Configure the API input](#7-configure-the-api-input)
8. [Configure log file collection (universal forwarder)](#8-configure-log-file-collection-universal-forwarder)
9. [Configure the app](#9-configure-the-app)
10. [CIM and data model acceleration](#10-cim-and-data-model-acceleration)
11. [Verify](#11-verify)
12. [Troubleshooting](#12-troubleshooting)
13. [Upgrading from the Pi-hole v5 add-on](#13-upgrading-from-the-pi-hole-v5-add-on)

---

## 1. Requirements

| Component | Version |
|---|---|
| Splunk Enterprise / Splunk Cloud Platform | 10.2 or later. The add-on uses the Python 3.13 runtime that ships with 10.2 (`python.required = 3.13`). |
| Pi-hole | v6.0 or later (FTL v6+, REST API under `/api`) |
| Splunk Common Information Model (CIM) | 5.x or later (tested with 8.8), needed for data models only |
| Network | Splunk instance that runs the API input → Pi-hole web server, TCP 80 or 443 (or your custom web port) |

Pi-hole v5 is **not** supported: the v5 `api.php` and `api_token` no longer exist in v6.

## 2. Plan the deployment

There are two ways to get data. Use one of them for DNS queries, not both – they describe the same queries
and the dashboards would count every query twice.

| | REST API input (recommended) | Log files via universal forwarder |
|---|---|---|
| DNS queries | one complete event per query (client, status, reply, upstream, DNSSEC, response time) | several lines per query (query / forwarded / reply) |
| Statistics, versions, lists, groups, clients, DHCP leases, network table, diagnosis messages | yes | no |
| DHCP transactions (DISCOVER/OFFER/REQUEST/ACK…) | leases only | yes |
| FTL and web server logs | no | yes |
| Needs software on the Pi-hole | no | universal forwarder |

**Typical setup:** API input for DNS queries and state, plus a universal forwarder for `FTL.log`,
`webserver.log` and – if Pi-hole is your DHCP server – the DHCP lines of `pihole.log`
(see [8.3](#83-dhcp-only-collection-when-the-api-collects-dns-queries)).

Where to install:

| Splunk instance | TA-pihole6 | pihole6_app |
|---|---|---|
| Search heads (incl. SHC via deployer) | yes | yes |
| Indexers (incl. indexer cluster via manager node) | yes | no |
| Heavy forwarder (recommended place for the API input) | yes | no |
| Universal forwarder on the Pi-hole host | yes (only for its `inputs.conf` / TZ) | no |
| Single instance | yes | yes |
| Splunk Cloud | install from file / private app; run the API input on a heavy forwarder or the IDM / Victoria inputs tier | yes |

## 3. Prepare Pi-hole: create an app password (expert mode)

The add-on logs in to the Pi-hole API with an **application password**. App passwords are separate from the
web interface password and are not affected by 2FA. The option to create one is only visible in **expert mode**.

### 3.1 Switch the web interface to expert mode

1. Open the Pi-hole web interface, e.g. `https://pi.hole/admin` or `http://<pihole-ip>/admin`, and log in.
2. Go to **Settings** in the left menu (any settings page, e.g. *Settings → System*).
3. At the top right of the settings page, change the toggle from **Basic** to **Expert**.
   Additional sections and pages (marked with a wrench icon 🔧) appear.

### 3.2 Create the app password

1. Open **Settings → Web interface / API**.
2. In the **Advanced Settings 🔧** box, click **Configure app password**.
3. Pi-hole shows a newly generated password. **Copy it now** – it is shown only once.
4. Click **Enable new app password** to activate it.

Important:

* There is **one** app password per Pi-hole. Creating a new one replaces the old one, so anything else that
  uses the old app password (Home Assistant, mobile apps, scripts) must be updated.
* Activating a new app password logs out all current API / web sessions.
* The add-on only reads data. **Permit destructive actions via API** (same box) is *not* needed; leave it
  disabled unless another tool needs it.
* If the Pi-hole has **no password at all**, leave the password empty in the add-on.

### 3.3 Check API access settings

Settings that can block the add-on (all under **Settings → All settings**, expert mode):

| Setting | What to check |
|---|---|
| `webserver.acl` | If set, it must allow the IP address of the Splunk instance that runs the API input. |
| `webserver.api.max_sessions` (default 16) | The add-on logs in and out on every run and uses one session at a time per input. |
| `misc.privacylevel` | 0 = everything is visible. 1 hides domains, 2 hides domains and clients, 3 disables the query log – the API then returns no queries. |
| `webserver.port` | Note the port(s) for the URL (e.g. `80o,443os`). |

### 3.4 HTTPS

Pi-hole v6 serves HTTPS with a **self-signed certificate** by default. In the add-on either

* use `https://...` and leave **Verify TLS certificate** off, or
* install a certificate that matches the host name (or put Pi-hole behind a reverse proxy) and turn verification on, or
* use `http://...` on a trusted network.

## 4. Prepare Pi-hole: logging options

Only needed if you collect log files. Run on the Pi-hole host (or set them under *Settings → All settings*):

```bash
# add the query id to every dnsmasq line and the client to all but upstream replies (recommended for log collection)
sudo pihole-FTL --config misc.extraLogging true
# detailed DHCP logging: vendor class, requested host name, lease time per transaction
sudo pihole-FTL --config dhcp.logging true
```

Both settings restart the DNS resolver for a moment.

Log files (Pi-hole v6 defaults):

| File | Content | Sourcetype |
|---|---|---|
| `/var/log/pihole/pihole.log` | dnsmasq DNS query log and DHCP lines (`dnsmasq-dhcp[...]`) | `pihole:dns`, DHCP lines → `pihole:dhcp` |
| `/var/log/pihole/FTL.log` | FTL engine log | `pihole:ftl` |
| `/var/log/pihole/webserver.log` | embedded web server log | `pihole:webserver` |

Pi-hole rotates the logs daily (`pihole.log.1`, `.2.gz`, …); monitor only the current file.
With Docker, mount `/var/log/pihole` from the container to the host and monitor the host path.

## 5. Prepare Splunk: index

Create an index, e.g. `pihole`, on the indexers (or in Splunk Cloud *Settings → Indexes*):

```ini
# indexes.conf
[pihole]
homePath   = $SPLUNK_DB/pihole/db
coldPath   = $SPLUNK_DB/pihole/colddb
thawedPath = $SPLUNK_DB/pihole/thaweddb
```

A busy home network produces roughly 10–30 MB per day of query data.

## 6. Install the add-on and the app

1. *Apps → Manage Apps → Install app from file* → `TA-pihole6-<version>.tar.gz` on every instance listed in
   [section 2](#2-plan-the-deployment); for clusters use the deployer / cluster manager / deployment server.
2. *Install app from file* → `pihole6_app-<version>.tar.gz` on the search heads.
3. Restart Splunk if prompted.

## 7. Configure the API input

On the instance that runs the input (heavy forwarder or single instance):

### 7.1 Add the Pi-hole server

*Apps → Pi-hole Technology Add-on for Splunk → Configuration → Pi-hole Servers → Add*

| Field | Value |
|---|---|
| Name | e.g. `pihole_home` |
| Pi-hole URL | base URL without `/admin` or `/api`, e.g. `https://pihole.example.lan` or `http://192.168.1.2` |
| App password | the password from [3.2](#32-create-the-app-password) (stored encrypted in Splunk) |
| Host name in Splunk | the host name the Pi-hole's log files are indexed with (usually its hostname, e.g. `pihole`). Dashboards then show API and log data of the same server together. Empty = host part of the URL. |
| Verify TLS certificate | see [3.4](#34-https) |
| Timeout | 30 seconds |

### 7.2 Create the inputs

*Inputs → Create New Input → Pi-hole API*. Two inputs per Pi-hole are recommended:

| Input | Data to collect | Interval | Index |
|---|---|---|---|
| `pihole_home_queries` | DNS queries | 60 | `pihole` |
| `pihole_home_state` | everything except DNS queries | 300 | `pihole` |

Query options:

* **Initial backfill** – how far back the first run reads (default 3600 s). Pi-hole keeps 24 h in memory.
* **Query settle delay** – queries younger than this are collected on the next run so that their reply is
  complete (default 10 s).
* **Page size** – queries per API call (default 1000).

The input keeps a checkpoint (timestamp and query ids), so restarts do not create gaps or duplicates.
After an outage (Splunk, network or Pi-hole down) it catches up from the checkpoint: ranges older than
23 hours are read from Pi-hole's long-term query database (`/api/queries?disk=true`, kept for
`database.maxDBdays`, 91 days by default) in 6-hour steps per run, the last 23 hours from memory.
JSON `null` values are dropped before indexing, so fields such as `cname` or `upstream` are simply absent
when Pi-hole has no value for them.

## 8. Configure log file collection (universal forwarder)

### 8.1 Forwarder on the Pi-hole host

1. Install the universal forwarder and point it at your indexers.
2. Install **TA-pihole6** on the forwarder (`$SPLUNK_HOME/etc/apps/TA-pihole6`).
3. Give the forwarder user read access:
   ```bash
   sudo usermod -aG pihole splunkfwd   # or the user the forwarder runs as
   sudo systemctl restart SplunkForwarder
   ```
4. Create `TA-pihole6/local/inputs.conf`:
   ```ini
   [monitor:///var/log/pihole/pihole.log]
   disabled = 0
   sourcetype = pihole:dns
   index = pihole

   [monitor:///var/log/pihole/FTL.log]
   disabled = 0
   sourcetype = pihole:ftl
   index = pihole

   [monitor:///var/log/pihole/webserver.log]
   disabled = 0
   sourcetype = pihole:webserver
   index = pihole
   ```

`pihole.log` has syslog time stamps without year and time zone. The forwarder sends its own time zone; if the
Pi-hole (or its container) logs in another zone than the forwarder host, add to `TA-pihole6/local/props.conf`:

```ini
[source::/var/log/pihole/pihole.log]
TZ = UTC
```

### 8.2 Splitting of DHCP lines

DHCP lines (`dnsmasq-dhcp[pid]: ...`) are moved to the sourcetype `pihole:dhcp` **at index time** on the
indexers / heavy forwarder. TA-pihole6 must therefore be installed on the first full Splunk instance the data
passes through.

### 8.3 DHCP only collection when the API collects DNS queries

To avoid indexing DNS queries twice, keep the API for queries and forward only the DHCP lines of `pihole.log`:

```ini
# TA-pihole6/local/inputs.conf on the forwarder
[monitor:///var/log/pihole/pihole.log]
disabled = 0
sourcetype = pihole:dns
index = pihole
```

```ini
# TA-pihole6/local/transforms.conf on indexers / heavy forwarder
[pihole_drop_dns_lines]
REGEX = ^\w{3}\s+\d+\s+[\d:]+\s+dnsmasq\[
DEST_KEY = queue
FORMAT = nullQueue
```

```ini
# TA-pihole6/local/props.conf on indexers / heavy forwarder
[pihole:dns]
TRANSFORMS-pihole_route = pihole_drop_dns_lines, pihole_route_dhcp
```

## 9. Configure the app

*Apps → Pi-hole Insights for Splunk → Alerts & Reports → Macros* (or *Settings → Advanced search → Search macros*, app
`pihole6_app`):

| Macro | Default | Change when |
|---|---|---|
| `pihole_index` | `index=pihole` | you use other index(es), e.g. `(index=dns OR index=pihole)` |
| `pihole_dns` | `` `pihole_index` sourcetype=pihole:api:query `` | you collect DNS queries only from log files: `` `pihole_index` sourcetype=pihole:dns `` |
| `pihole_dhcp` | `` `pihole_index` sourcetype=pihole:dhcp `` | – |
| `pihole_summariesonly` | `summariesonly=false` | after data model acceleration: `summariesonly=true` |

Saved searches (all disabled by default, *Alerts & Reports → Saved searches*):

| Search | Purpose |
|---|---|
| Pi-hole - Client Lookup - Gen | hourly, builds `pihole_client_lookup` (IP → host name, MAC, vendor) |
| Pi-hole - Blocking Disabled | alert when blocking is disabled |
| Pi-hole - Diagnosis Messages | alert on new Pi-hole diagnosis messages |
| Pi-hole - Gravity Not Updated | alert when block lists are older than 8 days |
| Pi-hole - FTL Errors | alert on FTL errors (log file collection) |

Enable them with *Edit → Enable*, and add alert actions as needed.

## 10. CIM and data model acceleration

| Data | Data model | Tags |
|---|---|---|
| `pihole:api:query`, `pihole:dns` | Network_Resolution (DNS) | `network resolution dns` |
| `pihole:dhcp` | Network_Sessions (DHCP) | `network session dhcp` (+ `start` / `end`) |

1. *Apps → Splunk Common Information Model → Settings*: add the Pi-hole index to **Network Resolution** and
   **Network Sessions** (or edit the macros `cim_Network_Resolution_indexes` and
   `cim_Network_Sessions_indexes`).
2. Optionally enable acceleration for these data models and set `pihole_summariesonly` to
   `summariesonly=true`.
3. Use the app's **Data & CIM Check** dashboard to confirm the mapping.

## 11. Verify

```spl
| tstats count where index=pihole by sourcetype host
```

```spl
| tstats count from datamodel=Network_Resolution.DNS where sourcetype=pihole* by sourcetype DNS.message_type DNS.reply_code
```

```spl
index=_internal source=*ta-pihole6* (events_ingested OR ERROR)
```

Expected after a few minutes: `pihole:api:query` every minute and the `pihole:api:*` state sourcetypes every
5 minutes, and (with the forwarder) `pihole:dns`, `pihole:ftl`, `pihole:webserver`, `pihole:dhcp`.

## 12. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `Unauthorized for /api/auth` / `Login failed` in `ta-pihole6_*.log` | Wrong or replaced app password – create one ([3.2](#32-create-the-app-password)) and update the server entry. |
| `Pi-hole requires a password but none is configured` | Enter the app password. |
| `Cannot reach https://...` | URL / port, firewall, `webserver.acl`; with `https` and a self-signed certificate turn off TLS verification. |
| `HTTP 429` or `api_seats_exceeded` | Too many API sessions: other tools leak sessions, raise `webserver.api.max_sessions`. |
| No `pihole:api:query` events, other API data present | `misc.privacylevel` is 3, or *Initial backfill* was 0 and no new queries yet. |
| Domains or clients show as `hidden` | `misc.privacylevel` 1 or 2. |
| `pihole:dns` time is off by hours | Set `TZ` for the source ([8.1](#81-forwarder-on-the-pi-hole-host)). |
| DHCP lines stay in `pihole:dns` | TA-pihole6 is not installed on the indexers / heavy forwarder. |
| No `src` on dnsmasq answer lines | Enable `misc.extraLogging` ([section 4](#4-prepare-pi-hole-logging-options)). Upstream `reply` lines never contain the client; use the API source for per-client answer statistics. |
| Dashboards empty | Check the `pihole_index` and `pihole_dns` macros and the time range. |
| API and log data appear as two servers | Set **Host name in Splunk** in the server entry to the host name of the log data. |

Add-on logs: `$SPLUNK_HOME/var/log/splunk/ta-pihole6_<input name>.log`. Log level:
*Configuration → Logging*.

## 13. Upgrading from the Pi-hole v5 add-on

* TA-pihole6 is a new add-on (`TA-pihole_dns` / `pihole_dns_app` can stay installed for old data, but disable
  their inputs).
* Data that a forwarder still sends with the old sourcetype `pihole` is renamed to `pihole:dns` /
  `pihole:dhcp` automatically. Change the monitor path to `/var/log/pihole/pihole.log` (v6 location).
* The v5 API token cannot be used; create an app password ([section 3](#3-prepare-pi-hole-create-an-app-password-expert-mode)).
