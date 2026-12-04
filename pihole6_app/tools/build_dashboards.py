#!/usr/bin/env python3
"""Generates the Dashboard Studio views of pihole6_app.

Run from anywhere: python3 tools/build_dashboards.py
Writes default/data/ui/views/*.xml
"""
import json
import os

VIEWS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "default", "data", "ui", "views")
W = 1440

HOST_FILTER = 'host="$host$"'


class Dash:
    def __init__(self, name, title, description, host_source="`pihole_index` sourcetype=pihole:*"):
        self.name = name
        self.title = title
        self.description = description
        self.viz = {}
        self.ds = {}
        self.inputs = {}
        self.structure = []
        self.global_inputs = []
        self.y = 0
        self.n = 0
        self.time_input()
        self.host_input(host_source)

    # ------------------------------------------------------------ inputs
    def time_input(self, default="-24h@h,now"):
        self.inputs["input_time"] = {
            "type": "input.timerange",
            "title": "Time range",
            "options": {"token": "global_time", "defaultValue": default},
        }
        self.global_inputs.append("input_time")

    def host_input(self, source):
        self.ds["ds_hosts"] = {
            "type": "ds.search",
            "name": "Pi-hole hosts",
            "options": {"query": "| tstats count where %s by host | fields host | sort host" % source},
        }
        self.dropdown("input_host", "Pi-hole server", "host", "ds_hosts", "host")

    def dropdown(self, key, title, token, ds, field, all_value="*"):
        self.inputs[key] = {
            "type": "input.dropdown",
            "title": title,
            "options": {
                "items": ">frame(label, value) | prepend(formattedStatics) | objects()",
                "token": token,
                "defaultValue": all_value,
            },
            "dataSources": {"primary": ds},
            "context": {
                "formattedConfig": {"number": {"prefix": ""}},
                "formattedStatics": ">statics | formatByType(formattedConfig)",
                "statics": [["All"], [all_value]],
                "label": '>primary | seriesByName("%s") | renameSeries("label") | formatByType(formattedConfig)' % field,
                "value": '>primary | seriesByName("%s") | renameSeries("value") | formatByType(formattedConfig)' % field,
            },
        }
        self.global_inputs.append(key)

    def text_input(self, key, title, token, default="*"):
        self.inputs[key] = {
            "type": "input.text",
            "title": title,
            "options": {"token": token, "defaultValue": default},
        }
        self.global_inputs.append(key)

    def static_dropdown(self, key, title, token, items, default):
        self.inputs[key] = {
            "type": "input.dropdown",
            "title": title,
            "options": {
                "items": [{"label": l, "value": v} for l, v in items],
                "token": token,
                "defaultValue": default,
            },
        }
        self.global_inputs.append(key)

    # ------------------------------------------------------------ panels
    def _search(self, query, name):
        self.n += 1
        key = "ds_%d" % self.n
        self.ds[key] = {"type": "ds.search", "name": name or key, "options": {"query": query}}
        return key

    def panel(self, vtype, title, query, w, h, x, options=None, description=None, extra=None):
        ds = self._search(query, title)
        key = "viz_%d" % self.n
        viz = {"type": vtype, "title": title, "dataSources": {"primary": ds}}
        if options:
            viz["options"] = options
        if description:
            viz["description"] = description
        if extra:
            viz.update(extra)
        self.viz[key] = viz
        self.structure.append({"item": key, "type": "block", "position": {"x": x, "y": self.y, "w": w, "h": h}})
        return key

    def row(self, panels, h):
        """panels: list of (vtype, title, query, options, width_fraction[, description])"""
        x = 0
        total = len(panels)
        for i, p in enumerate(panels):
            vtype, title, query = p[0], p[1], p[2]
            options = p[3] if len(p) > 3 else None
            frac = p[4] if len(p) > 4 and p[4] else 1.0 / total
            desc = p[5] if len(p) > 5 else None
            w = int(round(W * frac)) if i < total - 1 else W - x
            self.panel(vtype, title, query, w, h, x, options, desc)
            x += w
        self.y += h

    def drill(self, title, handlers):
        hits = [v for v in self.viz.values() if v.get("title") == title]
        assert hits, title
        for v in hits:
            v["eventHandlers"] = handlers

    def drill_search_all(self):
        """Open the panel search for every panel without a specific drilldown."""
        for v in self.viz.values():
            if v.get("dataSources") and "eventHandlers" not in v:
                v["eventHandlers"] = [{"type": "drilldown.linkToSearch", "options": {"type": "auto", "newTab": True}}]

    def markdown(self, text, h=60):
        self.n += 1
        key = "viz_md_%d" % self.n
        self.viz[key] = {"type": "splunk.markdown", "options": {"markdown": text, "fontSize": "small"}}
        self.structure.append({"item": key, "type": "block", "position": {"x": 0, "y": self.y, "w": W, "h": h}})
        self.y += h

    # ------------------------------------------------------------ output
    def definition(self):
        self.drill_search_all()
        return {
            "title": self.title,
            "description": self.description,
            "inputs": self.inputs,
            "dataSources": self.ds,
            "visualizations": self.viz,
            "defaults": {
                "dataSources": {
                    "ds.search": {
                        "options": {
                            "queryParameters": {
                                "earliest": "$global_time.earliest$",
                                "latest": "$global_time.latest$",
                            }
                        }
                    }
                }
            },
            "layout": {
                "type": "grid",
                "options": {"width": W, "height": max(self.y, 400)},
                "structure": self.structure,
                "globalInputs": self.global_inputs,
            },
        }

    def write(self):
        body = json.dumps(self.definition(), indent=2)
        assert "]]>" not in body
        xml = (
            '<dashboard version="2" theme="light">\n'
            "  <label>{title}</label>\n"
            "  <description>{desc}</description>\n"
            "  <definition><![CDATA[\n{body}\n  ]]></definition>\n"
            '  <meta type="hiddenElements"><![CDATA[\n{{"hideEdit": false, "hideOpenInSearch": false, "hideExport": false}}\n  ]]></meta>\n'
            "</dashboard>\n"
        ).format(title=_xml(self.title), desc=_xml(self.description), body=body)
        path = os.path.join(VIEWS, self.name + ".xml")
        with open(path, "w", encoding="utf-8") as f:
            f.write(xml)
        print("wrote", path)


def _xml(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def link(dashboard, **tokens):
    toks = [{"token": "global_time.earliest", "value": "$global_time.earliest$"},
            {"token": "global_time.latest", "value": "$global_time.latest$"},
            {"token": "host", "value": "$host$"}]
    toks += [{"token": k, "value": v} for k, v in tokens.items()]
    return [{"type": "drilldown.linkToDashboard",
             "options": {"app": "pihole6_app", "dashboard": dashboard, "newTab": False, "tokens": toks}}]


SV = "splunk.singlevalue"
LINE = "splunk.line"
AREA = "splunk.area"
COL = "splunk.column"
BAR = "splunk.bar"
PIE = "splunk.pie"
TABLE = "splunk.table"

DNS = '`pihole_dns` ' + HOST_FILTER
STACKED = {"stackMode": "stacked", "legendDisplay": "bottom"}
NUM = {"numberPrecision": 0}
PCT = {"unit": "%", "numberPrecision": 1}
TBL = {"count": 10}


def overview():
    d = Dash("pihole_overview", "Pi-hole Overview",
             "DNS activity across all Pi-hole v6 servers: volume, blocking, clients and domains.")
    d.row([
        (SV, "Total queries", DNS + " | stats sum(pihole_query_count) as queries", NUM),
        (SV, "Blocked queries", DNS + " | stats sum(pihole_blocked_count) as blocked", NUM),
        (SV, "Percent blocked", DNS + " | stats sum(pihole_query_count) as q sum(pihole_blocked_count) as b | eval percent_blocked=round(100*b/q,1) | fields percent_blocked", PCT),
        (SV, "Active clients", DNS + " pihole_query_count=1 | stats dc(src) as clients", NUM),
        (SV, "Unique domains", DNS + " pihole_query_count=1 | stats dc(query) as domains", NUM),
        (SV, "Domains on blocklists", "`pihole_index` sourcetype=pihole:api:summary " + HOST_FILTER +
         " | stats latest(gravity.domains_being_blocked) as g by host | stats sum(g) as domains_on_blocklists", NUM),
    ], 130)
    d.row([
        (AREA, "Queries over time (allowed vs blocked)",
         DNS + " pihole_query_count=1 OR pihole_blocked_count=1 | eval result=if(pihole_blocked_count=1, \"blocked\", \"allowed\") | timechart sum(pihole_query_count) as total sum(pihole_blocked_count) as blocked | eval allowed=total-blocked | fields _time allowed blocked",
         dict(STACKED, seriesColorsByField={"allowed": "#1c8a5e", "blocked": "#d41f1f"}), 0.65),
        (PIE, "Query types", DNS + " pihole_query_count=1 | stats count by record_type | sort - count", None, 0.35),
    ], 320)
    d.row([
        (TABLE, "Top permitted domains", DNS + " pihole_query_count=1 pihole_blocked_count=0 | stats count as queries dc(src) as clients by query | sort - queries | head 15", TBL),
        (TABLE, "Top blocked domains", DNS + " pihole_blocked_count=1 | stats count as blocked dc(src) as clients by query | sort - blocked | head 15", TBL),
        (TABLE, "Top clients", DNS + " pihole_query_count=1 | stats sum(pihole_query_count) as queries sum(pihole_blocked_count) as blocked latest(src_name) as name by src | eval percent_blocked=round(100*blocked/queries,1) | sort - queries | head 15", TBL),
    ], 420)
    d.row([
        (BAR, "Query status (API)", DNS + " sourcetype=pihole:api:query | stats count by pihole_status_effective | rename pihole_status_effective as pihole_status | sort - count", {"legendDisplay": "off"}),
        (BAR, "Reply codes", DNS + " message_type=Response | stats count by reply_code | sort - count", {"legendDisplay": "off"}),
        (PIE, "Upstream servers", DNS + " upstream=* upstream!=null | stats count by upstream | sort - count", None),
    ], 300)
    d.drill("Top permitted domains", link("pihole_query_explorer", domain="row.query.value"))
    d.drill("Top blocked domains", link("pihole_query_explorer", domain="row.query.value", action="blocked"))
    d.drill("Top clients", link("pihole_client_activity", src="row.src.value"))
    d.drill("Query types", link("pihole_query_explorer", rtype="row.record_type.value"))
    d.drill("Query status (API)", link("pihole_query_explorer", status="row.pihole_status.value"))
    d.drill("Reply codes", link("pihole_query_explorer", reply="row.reply_code.value"))
    d.row([
        (LINE, "Average response time of forwarded queries (ms)", DNS + " pihole_status=FORWARDED response_time>0 | eval response_ms=response_time*1000 | timechart avg(response_ms) as avg_ms perc95(response_ms) as p95_ms", {"legendDisplay": "bottom"}),
        (LINE, "Queries per Pi-hole server", DNS + " | timechart sum(pihole_query_count) by host", {"legendDisplay": "bottom"}),
    ], 300)
    d.write()


def query_explorer():
    d = Dash("pihole_query_explorer", "Query Explorer",
             "Search individual DNS queries by domain, client, status and result.")
    d.text_input("input_domain", "Domain (wildcards)", "domain", "*")
    d.text_input("input_client", "Client IP / name (wildcards)", "client", "*")
    d.static_dropdown("input_action", "Result", "action", [("All", "*"), ("Allowed", "allowed"), ("Blocked", "blocked")], "*")
    d.text_input("input_type", "Record type", "rtype", "*")
    d.text_input("input_status", "Pi-hole status", "status", "*")
    d.text_input("input_reply", "Reply code", "reply", "*")
    flt = DNS + ' query="$domain$" (src="$client$" OR src_name="$client$") action="$action$" record_type="$rtype$" | fillnull value="-" pihole_status reply_code | search pihole_status="$status$" reply_code="$reply$"'
    d.row([
        (COL, "Matching queries over time", flt + " pihole_query_count=1 OR pihole_blocked_count=1 | eval result=if(pihole_blocked_count=1,\"blocked\",\"allowed\") | timechart count by result",
         dict(STACKED, seriesColorsByField={"allowed": "#1c8a5e", "blocked": "#d41f1f"})),
    ], 250)
    d.row([
        (TABLE, "Queries",
         flt + " | head 1000 | eval time=strftime(_time, \"%F %T\"), response_ms=round(response_time*1000,1) | table time host src src_name query record_type action pihole_status reply_code response_ms upstream answer",
         {"count": 25}),
    ], 760)
    d.drill("Queries", link("pihole_client_activity", src="row.src.value"))
    d.write()


def client_activity():
    d = Dash("pihole_client_activity", "Client Activity",
             "Behaviour of a single client: what it resolves, what gets blocked and when.")
    d.ds["ds_clients"] = {"type": "ds.search", "name": "clients",
                          "options": {"query": DNS + " pihole_query_count=1 | stats count by src | sort - count | head 500 | fields src",
                                      "queryParameters": {"earliest": "$global_time.earliest$", "latest": "$global_time.latest$"}}}
    d.dropdown("input_src", "Client", "src", "ds_clients", "src")
    flt = DNS + ' src="$src$"'
    d.row([
        (SV, "Queries", flt + " | stats sum(pihole_query_count) as queries", NUM),
        (SV, "Blocked", flt + " | stats sum(pihole_blocked_count) as blocked", NUM),
        (SV, "Unique domains", flt + " pihole_query_count=1 | stats dc(query) as domains", NUM),
        (SV, "Hostname", flt + " | stats latest(src_name) as name | fillnull value=\"-\" name", None),
    ], 120)
    d.row([
        (AREA, "Activity", flt + " pihole_query_count=1 OR pihole_blocked_count=1 | timechart sum(pihole_query_count) as total sum(pihole_blocked_count) as blocked | eval allowed=total-blocked | fields _time allowed blocked",
         dict(STACKED, seriesColorsByField={"allowed": "#1c8a5e", "blocked": "#d41f1f"})),
    ], 260)
    d.row([
        (TABLE, "Top domains", flt + " pihole_query_count=1 | stats count by query | sort - count | head 20", TBL),
        (TABLE, "Blocked domains", flt + " pihole_blocked_count=1 | stats count latest(pihole_status) as status by query | sort - count | head 20", TBL),
        (TABLE, "Domains first seen in this time range", flt + " pihole_query_count=1 | stats min(_time) as first_seen count by query | sort - first_seen | head 20 | eval first_seen=strftime(first_seen, \"%F %T\")", TBL),
    ], 440)
    for t in ("Top domains", "Domains first seen in this time range"):
        d.drill(t, link("pihole_query_explorer", domain="row.query.value", client="$src$"))
    d.drill("Blocked domains", link("pihole_query_explorer", domain="row.query.value", client="$src$", action="blocked"))
    d.write()


def server_health():
    api = "`pihole_index` " + HOST_FILTER
    d = Dash("pihole_server_health", "Server Health",
             "Versions, blocking status, gravity, resources, upstreams and FTL log messages.")
    d.row([
        (TABLE, "Pi-hole servers",
         "(" + api + " sourcetype=pihole:api:info endpoint=info/version) OR (" + api + " sourcetype=pihole:api:summary) OR (" + api + " sourcetype=pihole:api:blocking) OR (" + api + " sourcetype=pihole:api:system endpoint=info/system)"
         " | stats latest(version.core.local.version) as core latest(version.ftl.local.version) as ftl latest(version.web.local.version) as web latest(version.core.remote.version) as core_latest latest(version.ftl.remote.version) as ftl_latest latest(blocking) as blocking latest(gravity.domains_being_blocked) as gravity_domains latest(gravity.last_update) as gravity_updated latest(system.uptime) as uptime by host"
         " | eval update_available=if(core!=core_latest OR ftl!=ftl_latest, \"yes\", \"no\"), gravity_updated=strftime(gravity_updated, \"%F %T\"), uptime=tostring(uptime, \"duration\")",
         {"count": 10}),
    ], 220)
    d.row([
        (LINE, "CPU load (%)", api + " sourcetype=pihole:api:system endpoint=info/system | timechart avg(system.cpu.%cpu) as cpu_percent avg(system.ftl.%cpu) as ftl_cpu_percent", {"legendDisplay": "bottom"}),
        (LINE, "Memory used (%)", api + " sourcetype=pihole:api:system endpoint=info/system | timechart avg(system.memory.ram.%used) as ram_percent avg(system.ftl.%mem) as ftl_mem_percent", {"legendDisplay": "bottom"}),
        (LINE, "CPU temperature", api + " sourcetype=pihole:api:system endpoint=info/sensors | timechart avg(sensors.cpu_temp) by host", {"legendDisplay": "bottom"}),
    ], 280)
    d.row([
        (LINE, "Queries per minute (FTL)", api + " sourcetype=pihole:api:system endpoint=info/ftl | timechart avg(ftl.query_frequency) as queries_per_minute by host", {"legendDisplay": "bottom"}),
        (TABLE, "Upstream servers", api + " sourcetype=pihole:api:upstreams | stats latest(count) as queries latest(statistics.response) as avg_response_s latest(statistics.variance) as variance by host name ip port | eval avg_response_ms=round(avg_response_s*1000,1), variance=round(variance,6) | fields - avg_response_s | sort - queries", TBL),
    ], 300)
    d.row([
        (COL, "FTL log messages by level", api + " sourcetype=pihole:ftl | timechart limit=0 count by log_level", STACKED, None,
         "Needs the FTL.log file input (Universal Forwarder on the Pi-hole host). Empty when only the REST API input is used."),
        (TABLE, "FTL warnings and errors", api + " sourcetype=pihole:ftl log_level IN (WARNING, WARN, ERR, ERROR, CRIT) | stats count latest(_time) as last_seen by host log_level message | sort - last_seen | eval last_seen=strftime(last_seen, \"%F %T\")", TBL, None,
         "Needs the FTL.log file input (Universal Forwarder on the Pi-hole host). Empty when only the REST API input is used."),
    ], 300)
    d.row([
        (TABLE, "Pi-hole diagnosis messages", api + " sourcetype=pihole:api:message | sort - _time | eval time=strftime(_time, \"%F %T\") | table time host type plain", TBL),
    ], 300)
    d.write()


def lists_filters():
    api = "`pihole_index` " + HOST_FILTER
    d = Dash("pihole_lists_filters", "Lists & Filters",
             "Subscribed lists, allow/deny domains and regex filters across Pi-hole servers, and which lists block the most.")
    d.row([
        (SV, "Enabled lists", api + " sourcetype=pihole:api:list earliest=-24h | dedup host id | where enabled=\"true\" OR enabled=1 | stats count", NUM),
        (SV, "Deny domains / regex", api + " sourcetype=pihole:api:domain earliest=-24h type=deny | dedup host id | stats count", NUM),
        (SV, "Allow domains / regex", api + " sourcetype=pihole:api:domain earliest=-24h type=allow | dedup host id | stats count", NUM),
        (SV, "Groups", api + " sourcetype=pihole:api:group earliest=-24h | dedup host id | stats count", NUM),
    ], 120)
    d.row([
        (TABLE, "Lists",
         api + " sourcetype=pihole:api:list | dedup host id | eval date_updated=strftime(date_updated, \"%F %T\") | table host id type address enabled number invalid_domains abp_entries status date_updated comment | sort host type id",
         {"count": 15}),
    ], 460)
    d.row([
        (TABLE, "Domains and regex filters",
         api + " sourcetype=pihole:api:domain | dedup host id | eval date_modified=strftime(date_modified, \"%F %T\") | table host type kind domain enabled comment date_modified | sort host type kind",
         {"count": 15}),
    ], 460)
    d.row([
        (TABLE, "Blocks per list (gravity)",
         DNS + " pihole_status IN (GRAVITY, GRAVITY_CNAME) adlist_id=* | stats count as blocked dc(query) as domains by host adlist_id"
         " | join type=left host adlist_id [search `pihole_index` sourcetype=pihole:api:list earliest=-7d | dedup host id | rename id as adlist_id | fields host adlist_id address comment]"
         " | table host adlist_id address comment blocked domains | sort - blocked", TBL),
        (TABLE, "Blocks per deny domain / regex",
         DNS + " pihole_status IN (REGEX, DENYLIST, REGEX_CNAME, DENYLIST_CNAME) domainlist_id=* | stats count as blocked dc(query) as domains by host domainlist_id pihole_status"
         " | join type=left host domainlist_id [search `pihole_index` sourcetype=pihole:api:domain earliest=-7d | dedup host id | rename id as domainlist_id domain as filter | fields host domainlist_id filter kind]"
         " | table host pihole_status filter blocked domains | sort - blocked", TBL),
    ], 420)
    d.write()


def dhcp_devices():
    api = "`pihole_index` " + HOST_FILTER
    dh = "`pihole_dhcp` " + HOST_FILTER
    d = Dash("pihole_dhcp_devices", "DHCP & Devices",
             "Pi-hole DHCP server: leases, DHCPv4/v6 transactions, failures, client vendors and the network table.")
    d.markdown("DHCP log panels need the pihole.log file input and Pi-hole's DHCP server enabled. "
               "Panels marked (API) come from the REST API input. Empty panels mean that source is not collected.", h=50)
    d.row([
        (SV, "Leases granted (ACK/REPLY)", dh + " signature IN (DHCPACK, DHCPREPLY) | stats count", NUM),
        (SV, "Distinct DHCP clients", dh + " signature IN (DHCPACK, DHCPREPLY) | stats dc(dest) as clients", NUM),
        (SV, "Failures (NAK / DECLINE / no address)", dh + " (signature IN (DHCPNAK, DHCPDECLINE) OR action=failure) | stats count", NUM),
        (SV, "Active leases (API)", api + " sourcetype=pihole:api:dhcp earliest=-2h | eventstats max(_time) as t by host | where _time=t | stats count as leases", NUM),
        (SV, "Known devices (API)", api + " sourcetype=pihole:api:device earliest=-24h | dedup host hwaddr | stats count", NUM),
    ], 120)
    d.row([
        (COL, "DHCP messages over time", dh + " signature=DHCP* | timechart limit=0 count by signature", STACKED, 0.6),
        (PIE, "Client vendor classes (dhcp.logging)", dh + " vendor_class=* | stats dc(transaction_id) as transactions by vendor_class | sort - transactions", None, 0.4),
    ], 300)
    d.row([
        (TABLE, "Current leases (from DHCP log)",
         dh + " signature IN (DHCPACK, DHCPREPLY) dest_ip=* | eval client=coalesce(dest_mac, duid) | stats latest(_time) as last_ack latest(dest_ip) as ip latest(dest_nt_host) as hostname latest(dhcp_version) as dhcp_version latest(interface) as interface count as acks by host client"
         " | join type=left host client [search " + dh + " signature=DHCPRELEASE | eval client=coalesce(dest_mac, duid) | stats latest(_time) as last_release by host client]"
         " | where isnull(last_release) OR last_release < last_ack | eval last_ack=strftime(last_ack, \"%F %T\") | table host client ip hostname dhcp_version interface acks last_ack | sort host ip", {"count": 15}),
    ], 440)
    d.row([
        (TABLE, "Failures and conflicts",
         dh + " (signature IN (DHCPNAK, DHCPDECLINE) OR action=failure OR conflict_name=* OR bad_interface=*) | eval detail=coalesce(reason, if(isnotnull(conflict_name), \"name conflict: \".conflict_name.\" for \".conflict_ip, null()), if(isnotnull(bad_interface), \"packet on interface without address: \".bad_interface, null())) | sort - _time | eval time=strftime(_time, \"%F %T\") | table time host signature interface dest_ip dest_mac detail", TBL),
        (TABLE, "New DHCP clients (first DISCOVER/SOLICIT in range)",
         dh + " signature IN (DHCPDISCOVER, DHCPSOLICIT) | eval client=coalesce(dest_mac, duid) | stats min(_time) as first_seen by host client | sort - first_seen | eval first_seen=strftime(first_seen, \"%F %T\")", TBL),
    ], 360)
    d.row([
        (TABLE, "DHCP transactions (dhcp.logging: xid, vendor, requested name, lease)",
         dh + " transaction_id=* | stats min(_time) as start values(signature) as messages latest(dest_ip) as ip latest(dest_mac) as mac latest(client_provided_name) as requested_name latest(dest_nt_host) as hostname latest(vendor_class) as vendor_class latest(lease_time) as lease_time latest(lease_scope) as lease_scope by host transaction_id | sort - start | head 500 | eval start=strftime(start, \"%F %T\") | table start host transaction_id messages ip mac requested_name hostname vendor_class lease_time lease_scope", {"count": 15}),
    ], 460)
    d.row([
        (TABLE, "Current leases (API)", api + " sourcetype=pihole:api:dhcp | eventstats max(_time) as t by host | where _time=t | eval expires=if(expires=0, \"never\", strftime(expires, \"%F %T\")) | table host ip hwaddr name expires clientid | sort host ip", TBL),
        (TABLE, "Network devices (API)", api + " sourcetype=pihole:api:device | dedup host hwaddr | eval lastQuery=if(lastQuery>0, strftime(lastQuery, \"%F %T\"), \"-\") | table host hwaddr macVendor ips{}.ip ips{}.name numQueries lastQuery | sort - numQueries", TBL),
    ], 420)
    d.write()


def data_check():
    d = Dash("pihole_data_check", "Data & CIM Check",
             "Which Pi-hole data is arriving and how it maps to the CIM Network_Resolution and Network_Sessions data models.",
             host_source="`pihole_index` sourcetype=pihole:*")
    d.row([
        (TABLE, "Pi-hole data by sourcetype",
         "| tstats count latest(_time) as last_event where `pihole_index` sourcetype=pihole* by host sourcetype"
         " | eval age_minutes=round((now()-last_event)/60, 1), expected_max=case(sourcetype=\"pihole:api:query\", 10, like(sourcetype, \"pihole:api:%\") AND sourcetype!=\"pihole:api:message\", 15, true(), null())"
         " | eval freshness=case(isnull(expected_max), \"-\", age_minutes>expected_max, \"STALE: check the input and _internal logs\", true(), \"OK\")"
         " | eval last_event=strftime(last_event, \"%F %T\") | table host sourcetype count last_event age_minutes freshness | sort host sourcetype", {"count": 20}),
    ], 380)
    d.row([
        (TABLE, "Network_Resolution (DNS) data model",
         "| tstats `pihole_summariesonly` count from datamodel=Network_Resolution.DNS where nodename=DNS sourcetype=pihole* by sourcetype DNS.message_type DNS.reply_code | sort sourcetype", TBL),
        (TABLE, "Network_Sessions (DHCP) data model",
         "| tstats `pihole_summariesonly` count from datamodel=Network_Sessions.All_Sessions where nodename=All_Sessions.DHCP sourcetype=pihole* by sourcetype All_Sessions.signature | sort sourcetype", TBL),
    ], 320)
    d.row([
        (TABLE, "CIM field coverage (DNS)",
         "`pihole_index` sourcetype IN (pihole:api:query, pihole:dns) tag=dns " + HOST_FILTER + " | head 5000 | fieldsummary query src src_ip dest record_type query_type message_type reply_code reply_code_id response_time duration answer transaction_id vendor_product dvc action | table field count distinct_count values", {"count": 20}),
    ], 480)
    d.write()


if __name__ == "__main__":
    os.makedirs(VIEWS, exist_ok=True)
    overview()
    query_explorer()
    client_activity()
    server_health()
    lists_filters()
    dhcp_devices()
    data_check()
