# Enterprise Security / ESCU compatibility (DNS)

Tested on Splunk Enterprise 10.6.1.1 with Enterprise Security, ES Content Update **6.10.0** and CIM **8.8.0**
(Network_Resolution accelerated), Pi-hole v6.6 / FTL v6.9, 2026-11-14.

Method: every saved search that uses the `Network_Resolution` data model was run with its `WHERE` clause
restricted to `sourcetype=pihole*`. To trigger the detections, test DNS queries were sent to the Pi-hole
(ngrok, no-ip, AnyDesk, Kerberos coercion pattern, 210 × `ANY`, random NXDOMAIN names, a 92-character name) and
collected through the API input. The log file column was run against 24 hours of the same Pi-hole's real
`pihole.log`; rules that need a specific domain were checked by their field logic (query lines carry `query`,
`record_type`, `src` and `message_type=Query` exactly like API events).

## Results

| Detection | Fields used | `pihole:api:query` (API) | `pihole:dns` (log file) |
|---|---|---|---|
| ES – Network - Excessive DNS Queries - Rule | message_type=QUERY, src | ✅ fires | ✅ (query lines) |
| ES – Network - Excessive DNS Failures - Rule | reply_code, src | ✅ fires | ⚠️ see note 2 |
| ESCU – Excessive DNS Failures | reply_code, query, src | ✅ fires | ✅ (src needs note 1) |
| ESCU – Large Volume of DNS ANY Queries | message_type=QUERY, record_type=ANY, dest | ✅ fires | ✅ (query lines) |
| ESCU – Ngrok Reverse Proxy on Network | query | ✅ fires | ✅ |
| ESCU – Detect Remote Access Software Usage DNS | query (+ lookup) | ✅ fires | ✅ |
| ESCU – Detect hosts connecting to dynamic domain providers | query (+ lookup) | ✅ fires | ✅ |
| ESCU – DNS Kerberos Coercion | query | ✅ fires | ✅ |
| ESCU – DNS Query Length With High Standard Deviation | query, record_type, src | ✅ fires | ✅ |
| ESCU – 3CX Supply Chain Attack Network Indicators | query (+ IOC lookup) | ✅ same logic as above, not triggered on purpose (real IOC domains) | ✅ |
| ESCU – Detect DNS Query to Decommissioned S3 Bucket | message_type=QUERY, query (+ lookup) | ✅ same logic; the `decommissioned_buckets` lookup is empty in this ESCU version | ✅ |
| ESCU – Discover DNS records | message_type=RESPONSE, answer | ❌ the API does not return answers | ✅ |
| ESCU – Detect Windows DNS SIGRed via Zeek | query_type SIG/KEY, flow_id | n/a – Zeek only | n/a |

ES DNS dashboards / key indicators (*DNS - Messages, Errors, Unique Queries, Query Sources*) use the same
fields and work with both sources.

## What the add-on does for this

* `message_type`: an API record is a complete transaction, so it is both `Query` and – once answered –
  `Response` (multivalue). Detections filtering on `QUERY` or on `RESPONSE` both see it; counts are not
  doubled because it is still one event.
* `reply_code` / `reply_code_id` follow CIM (`NoError`/0, `ServFail`/2, `NXDomain`/3, `NotImp`/4,
  `Refused`/5); CIM 8 turns them into "No Error", "Non-Existent Domain", ….
* `record_type` uses the DNS type names (`A`, `AAAA`, `ANY`, `HTTPS`, …), `query_type` is `Query`.
* `src` = client IP, `dest` = the Pi-hole, `vendor_product` = `Pi-hole`, `response_time`/`duration` in seconds.
* Pi-hole stores domains in lower case; tstats matching is case-insensitive, so mixed-case patterns such as
  `*1UWhRC*` still match.

## Notes

1. **Log file source – client on answer lines.** Standard dnsmasq answer lines (`reply`, `cached`,
   `gravity blocked`, …) do not contain the client, so `src` is empty on `Response` events. Enable
   `misc.extraLogging` on the Pi-hole (`sudo pihole-FTL --config misc.extraLogging true`): query, `forwarded`,
   `cached`, blocked and local answers then carry the client, and every line carries the query id
   (`transaction_id`). Answers that come back from the upstream server (`UDP <id> reply <domain> is …`) still
   have **no client** – dnsmasq does not log it there. Verified after a clean reinstall on 2026-11-14: 18 % of
   the extra-format answer lines were upstream replies without `src`. Detections that group answers by `src`
   (*Excessive DNS Failures*) therefore miss forwarded NXDOMAIN/SERVFAIL answers on the log source. Use the API
   source for these detections: every API event has the client.
2. **Log file source – ES "Excessive DNS Failures".** The ES rule counts every event whose `reply_code` is not
   "No error". dnsmasq query lines have no reply yet (`reply_code` = `unknown` in the data model), so with the
   log source each client with more than 100 queries would match. Use the API source for DNS queries (default),
   or add `AND "DNS.reply_code"!="unknown"` to the rule (the ESCU version already does this).
3. **Answers.** `answer` is only available from the log file. The API does not return resolved addresses.
4. **Real alerts in the lab.** The failure rules fired on genuine traffic too (reverse lookups of Proxmox
   host names that end in NXDOMAIN); tune with the detections' `_filter` macros.
5. **Tuning the filter macros.** Benign patterns seen on a home/lab Pi-hole, to exclude in the ESCU
   `_filter` macros (Settings > Advanced search > Search macros, app DA-ESS-ContentUpdate) before enabling
   the failure and query-length rules:

   | Pattern | Source | Rules affected |
   |---|---|---|
   | `*-pve`, `*-pve.<your domain>` | Proxmox hosts resolving their kernel version string | Excessive DNS Failures |
   | `this-url-does-not-exist-*.invalid` | Browser / OS captive-portal and hijack checks | DNS Query Length With High Standard Deviation |
   | `*._dns-sd._udp.*` | macOS/iOS wide-area Bonjour browsing (bursts on VPN interfaces) | Excessive DNS Failures, Excessive DNS Queries |
   | `mask.icloud.com`, `mask-h2.icloud.com` | iCloud Private Relay retries when Pi-hole blocks it | Excessive DNS Queries |

   Example for `excessive_dns_failures_filter`:
   `search NOT query IN ("*-pve", "*-pve.*", "*._dns-sd._udp.*")`. The add-on itself does not change ES or
   ESCU content.
