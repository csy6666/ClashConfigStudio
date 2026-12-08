"""Ephemeral Clash.Meta configuration generator."""
import json
import os
import re
import copy
import threading
import ipaddress
import time
from urllib.parse import urlsplit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from proxy_chain import normalize_proxy_chains, node_reference_id
from source_fetch import fetch_subscription, FetchError, TIMEOUT as FETCH_TIMEOUT
from stateless_subscription import decode_link, SubscriptionLinkError
from short_links import ShortLinkStore

import yaml
import safe_yaml
from generate_clash_config import parse_subscription, normalize_proxies, normalize_endpoint_overrides, _clash_proxy, _apply_dns_preset, _ICON_FILES, build, RULE_PRESETS, SERVICE_NAMES, REGION_NAMES, ICON_SETS, DNS_PRESETS, RESERVED_GROUP_NAMES, CTRADER_DIRECT_DOMAINS

MAX_REQUEST = 2 * 1024 * 1024
MAX_NODES = 1000
ROOT = Path(__file__).parent
REQUEST_TIMEOUT = 15
MAX_CONCURRENT = 8
short_store = ShortLinkStore(os.environ["SHORT_LINK_DIR"], os.environ["SHORT_LINK_KEY_FILE"]) if os.environ.get("SHORT_LINK_DIR") else None


class RuleValidationError(ValueError):
    pass


def parse_nodes(raw):
    sources = [raw] if isinstance(raw, str) else raw
    if not isinstance(sources, list) or not 1 <= len(sources) <= 8 or any(not isinstance(item, str) or not item.strip() for item in sources):
        raise ValueError("provide one to eight nonempty sources")
    if sum(len(item.encode("utf-8")) for item in sources) > MAX_REQUEST:
        raise ValueError("sources are too large")
    proxies = []
    for raw_source in sources:
        source = parse_subscription(raw_source.encode("utf-8"))
        if not isinstance(source.get("proxies"), list) or not all(isinstance(node, dict) for node in source["proxies"]):
            raise ValueError("invalid nodes")
        if any(any(isinstance(key, str) and key.startswith("_") for key in node) for node in source["proxies"]):
            raise ValueError("source nodes must not contain internal fields")
        proxies.extend(source["proxies"])
        if len(proxies) > MAX_NODES:
            raise ValueError("too many nodes")
    nodes = normalize_proxies({"proxies": proxies, "_max_normalized_nodes": MAX_NODES})
    if not nodes:
        raise ValueError("missing nodes")
    return nodes


def validate_providers(raw, valid_targets):
    if not isinstance(raw, list) or len(raw) > 8:
        raise ValueError("at most eight rule providers are allowed")
    result, names = [], set()
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("invalid rule provider")
        name, url = item.get("name"), item.get("url")
        behavior, fmt = item.get("behavior"), item.get("format")
        target, interval = item.get("outbound"), item.get("interval")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", name) or name.casefold() in names:
            raise ValueError("invalid rule provider name")
        names.add(name.casefold())
        if not isinstance(url, str) or len(url) > 2048 or any(ord(c) <= 32 for c in url):
            raise ValueError("invalid rule provider URL")
        try:
            parsed = urlsplit(url)
            if parsed.scheme.lower() != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.fragment or parsed.port == 0:
                raise ValueError("invalid rule provider URL")
        except ValueError:
            raise ValueError("invalid rule provider URL") from None
        if behavior not in {"domain", "classical", "ipcidr"} or fmt not in {"yaml", "text", "mrs"} or (fmt == "mrs" and behavior == "classical"):
            raise ValueError("invalid rule provider format")
        if target not in valid_targets or type(interval) is not int or not 300 <= interval <= 604800:
            raise ValueError("invalid rule provider target or interval")
        result.append({"name": name, "url": url, "behavior": behavior, "format": fmt, "outbound": target, "interval": interval})
    return result


def generate(payload, node_choices=False):
    if not isinstance(payload, dict):
        raise ValueError("invalid request")
    mode = payload.get("mode")
    preset = payload.get("preset")
    if mode not in ("template", "nodes") or preset not in ({"standard", "global", "custom"} | set(RULE_PRESETS)):
        raise ValueError("invalid options")
    options = payload.get("options", {})
    if not isinstance(options, dict):
        raise ValueError("invalid options")
    nodes = []
    if mode == "nodes":
        nodes = parse_nodes(payload.get("sources", payload.get("content")))
        if "excluded_node_ids" in options or "node_renames_by_id" in options:
            options = dict(options)
            excluded_ids = options.pop("excluded_node_ids", [])
            rename_ids = options.pop("node_renames_by_id", [])
            if not isinstance(excluded_ids, list) or not isinstance(rename_ids, list) or any(not isinstance(item, str) for item in excluded_ids) or any(not isinstance(item, dict) or set(item) != {"node_id", "name"} or not isinstance(item["node_id"], str) for item in rename_ids):
                raise ValueError("invalid stable node selections")
            if "excluded_node_indices" in options or "node_renames" in options:
                raise ValueError("ambiguous node selections")
            indices = {}
            for index, node in enumerate(nodes):
                indices.setdefault(node["_node_id"], []).append(index)
            def unique_index(node_id):
                matches = indices.get(node_id, [])
                if len(matches) != 1:
                    raise ValueError("selected node missing or ambiguous")
                return matches[0]
            options["excluded_node_indices"] = [unique_index(item) for item in excluded_ids]
            options["node_renames"] = [{"index": unique_index(item["node_id"]), "name": item["name"]} for item in rename_ids]
        referenced = []
        for key in ("custom_node_groups", "endpoint_overrides"):
            entries = options.get(key, [])
            if not isinstance(entries, list):
                raise ValueError("invalid node references")
            for entry in entries:
                if not isinstance(entry, dict) or not isinstance(entry.get("node_ids"), list):
                    raise ValueError("invalid node references")
                referenced.extend(entry["node_ids"])
        counts = {}
        for node in nodes:
            counts[node["_node_id"]] = counts.get(node["_node_id"], 0) + 1
        if any(not isinstance(item, str) or counts.get(item, 0) != 1 for item in referenced):
            raise ValueError("selected node missing or ambiguous")
        renames = options.get("node_renames", [])
        if not isinstance(renames, list) or len(renames) > len(nodes):
            raise ValueError("invalid node renames")
        seen_indices = set()
        for rename in renames:
            if not isinstance(rename, dict):
                raise ValueError("invalid node rename")
            index, name = rename.get("index"), rename.get("name")
            if type(index) is not int or not 0 <= index < len(nodes) or index in seen_indices or not isinstance(name, str) or not name.strip() or len(name.strip()) > 256 or any(ord(char) < 32 or char == ',' for char in name):
                raise ValueError("invalid node rename")
            seen_indices.add(index)
            nodes[index]["name"] = name.strip()
        excluded = options.get("excluded_node_indices", [])
        if not isinstance(excluded, list) or len(excluded) > len(nodes) or any(type(index) is not int or index < 0 or index >= len(nodes) for index in excluded) or len(set(excluded)) != len(excluded):
            raise ValueError("invalid excluded node indices")
        excluded_set = set(excluded)
        nodes = [node for index, node in enumerate(nodes) if index not in excluded_set]
        if not nodes:
            raise ValueError("all nodes excluded")
        sort_mode = options.get("node_sort", "source")
        if not isinstance(sort_mode, str) or sort_mode not in {"source", "name", "protocol"}:
            raise ValueError("invalid node sort order")
        if sort_mode == "name":
            nodes.sort(key=lambda node: str(node.get("name", "")).casefold())
        elif sort_mode == "protocol":
            nodes.sort(key=lambda node: (str(node.get("type", "")).casefold(), str(node.get("name", "")).casefold()))
        if len({str(node.get("name", "")).casefold() for node in nodes}) != len(nodes):
            raise ValueError("duplicate node names")
        endpoint_overrides = options.get("endpoint_overrides", [])
        if not isinstance(endpoint_overrides, list) or len(endpoint_overrides) > 8:
            raise ValueError("invalid endpoint overrides")
        selected_nodes = nodes
        compiled = []
        for override in endpoint_overrides:
            if not isinstance(override, dict):
                raise ValueError("invalid endpoint override")
            ids = override.get("node_ids")
            if not isinstance(ids, list) or not ids or any(not isinstance(item, str) for item in ids) or len(set(ids)) != len(ids):
                raise ValueError("endpoint override requires selected nodes")
            selected = [node for node in selected_nodes if node["_node_id"] in ids]
            if {node["_node_id"] for node in selected} != set(ids) or len(selected) != len(ids):
                raise ValueError("endpoint override refers to unavailable nodes")
            if any(str(node.get("network", "")).lower() != "ws" for node in selected):
                raise ValueError("endpoint override requires WebSocket nodes")
            compiled.append({"addresses": override.get("addresses"), "mode": override.get("mode"), "name_suffix": override.get("name_suffix", ""), "transport": "ws", "name_exact": [node["name"] for node in selected]})
        if compiled:
            affected = {node_id for override in endpoint_overrides for node_id in override["node_ids"]}
            nodes = copy.deepcopy(nodes)
            for node in nodes:
                if node["_node_id"] not in affected:
                    continue
                server = node.get("server")
                if isinstance(server, str) and server:
                    if node.get("tls") and not node.get("servername"):
                        node["servername"] = server
                    ws = node.setdefault("ws-opts", {})
                    if not isinstance(ws, dict):
                        raise ValueError("invalid websocket options")
                    headers = ws.setdefault("headers", {})
                    if not isinstance(headers, dict):
                        raise ValueError("invalid websocket headers")
                    if not any(str(key).lower() == "host" for key in headers):
                        headers["Host"] = server
            nodes = normalize_proxies({"proxies": nodes, "_endpoint_overrides": normalize_endpoint_overrides(compiled), "_max_normalized_nodes": MAX_NODES})
    names = [node.get("name") for node in nodes]
    reserved = {name.casefold() for name in RESERVED_GROUP_NAMES}
    if any(not isinstance(name, str) or not name or name.casefold() in reserved for name in names) or len({name.casefold() for name in names}) != len(names):
        raise ValueError("invalid node names")
    if node_choices:
        if mode != "nodes":
            raise ValueError("node choices require nodes")
        return [{"id": node["_node_id"], "variant_id": node_reference_id(node), "name": node["name"], "type": node.get("type", "")} for node in nodes]
    config = {
        "mixed-port": 7890, "allow-lan": False, "mode": "rule", "log-level": "info", "ipv6": True,
        "dns": {"enable": True, "enhanced-mode": "fake-ip", "ipv6": True,
                "default-nameserver": ["223.5.5.5", "1.1.1.1"],
                "nameserver": ["https://dns.alidns.com/dns-query", "https://1.1.1.1/dns-query"]},
        "proxies": [_clash_proxy(node) for node in nodes],
        "proxy-groups": [{"name": "节点选择", "type": "select", "proxies": names + ["DIRECT"]}],
        "rules": (["GEOSITE,private,DIRECT", "GEOIP,private,DIRECT,no-resolve", "GEOSITE,cn,DIRECT", "GEOIP,CN,DIRECT,no-resolve"] if preset == "standard" else []) + ["MATCH,节点选择"],
    }
    if (options.get("custom_node_groups") or options.get("proxy_chains") or options.get("service_node_groups")) and preset in {"standard", "global"}:
        raise ValueError("node groups and chains require a ConfigHarbor preset")
    group_mode = options.get("group_mode", "select")
    if group_mode not in {"select", "url-test", "fallback", "load-balance"}:
        raise ValueError("invalid group mode")
    if preset in RULE_PRESETS or preset == "custom":
        policy = {"preset": preset, "region_mode": group_mode, "service_mode": options.get("service_mode", "select"), "icon_set": options.get("icon_set", "configharbor"), "dns_preset": options.get("dns_preset", "current")}
        groups = options.get("custom_node_groups", [])
        if groups and mode != "nodes":
            raise ValueError("node groups require nodes")
        if groups:
            available = {node["_node_id"] for node in nodes}
            if not isinstance(groups, list) or any(not isinstance(group, dict) or not isinstance(group.get("node_ids"), list) or not set(group["node_ids"]) <= available for group in groups):
                raise ValueError("node group members are invalid")
            policy["custom_node_groups"] = groups
        policy["service_node_groups"] = options.get("service_node_groups", {})
        if preset == "custom":
            for key in ("services", "service_order", "regions", "include_ads", "include_geo", "include_c_trader", "include_mt5"):
                if key in options:
                    policy[key] = options[key]
        chains = normalize_proxy_chains(options.get("proxy_chains", []))
        if chains and mode != "nodes":
            raise ValueError("proxy chains require nodes")
        for chain in chains:
            refs = chain.get("hop_refs")
            if not refs or any(not isinstance(ref, dict) or ("node_id" not in ref and not (index == 0 and "group" in ref)) for index, ref in enumerate(refs)):
                raise ValueError("proxy chain nodes require stable references")
        config = build({"proxies": nodes, "_rule_policy": policy, "_proxy_chains": chains, "_max_normalized_nodes": MAX_NODES})
        if preset == "custom" and "rule_order" in options:
            order = options["rule_order"]
            special = {"广告拦截", "地理分流", "cTrader", "Pepperstone MT5"}
            allowed = set(SERVICE_NAMES) | special
            if not isinstance(order, list) or any(not isinstance(item, str) or item not in allowed for item in order) or len(set(order)) != len(order):
                raise ValueError("invalid rule order")
            enabled = set(policy.get("services", [])) | {label for label, key in (("广告拦截", "include_ads"), ("地理分流", "include_geo"), ("cTrader", "include_c_trader"), ("Pepperstone MT5", "include_mt5")) if policy.get(key, True)}
            if set(order) != enabled:
                raise ValueError("rule order must match enabled rules")
            ranks = {name: index for index, name in enumerate(order)}
            def category(rule):
                parts = rule.split(",")
                if rule.startswith("GEOSITE,category-ads-all,"): return "广告拦截"
                if parts[:2] in (["GEOSITE", "cn"], ["GEOIP", "CN"], ["GEOSITE", "geolocation-!cn"]): return "地理分流"
                if len(parts) >= 3 and (parts[2] == "cTrader插件算法" or (parts[0] == "DOMAIN" and parts[1] in CTRADER_DIRECT_DOMAINS)): return "cTrader"
                if len(parts) >= 3 and parts[2] == "Pepperstone-MT5": return "Pepperstone MT5"
                if len(parts) >= 3 and parts[2] in SERVICE_NAMES: return parts[2]
                return None
            fixed = [rule for rule in config["rules"] if category(rule) is None and not rule.startswith("MATCH,")]
            ranked = [rule for rule in config["rules"] if category(rule) in ranks]
            ranked.sort(key=lambda rule: ranks[category(rule)])
            config["rules"] = fixed + ranked + [rule for rule in config["rules"] if rule.startswith("MATCH,")]
        # Empty automatic groups are invalid. A node-free template remains usable.
        for group in config["proxy-groups"]:
            if not group.get("proxies"):
                group["proxies"] = ["DIRECT"]
    port = options.get("port", 7890)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("invalid port")
    config["mixed-port"] = port
    for field, default in (("ipv6", True), ("allow-lan", False)):
        value = options.get(field, default)
        if type(value) is not bool:
            raise ValueError("invalid boolean")
        config[field] = value
    config["dns"]["ipv6"] = config["ipv6"]
    dns_preset = options.get("dns_preset", "current")
    if dns_preset not in DNS_PRESETS:
        raise ValueError("invalid dns preset")
    if preset in {"standard", "global"}:
        config["dns"].update({"respect-rules": True, "proxy-server-nameserver": ["223.5.5.5", "119.29.29.29"], "direct-nameserver": ["https://dns.alidns.com/dns-query"], "nameserver-policy": {"geosite:cn": ["https://dns.alidns.com/dns-query"], "geosite:geolocation-!cn": ["https://1.1.1.1/dns-query"]}})
        _apply_dns_preset(config["dns"], dns_preset)
    dns = options.get("dns", "fake-ip")
    if dns not in {"fake-ip", "redir-host"}:
        raise ValueError("invalid dns mode")
    config["dns"]["enhanced-mode"] = dns
    if dns != "fake-ip":
        config["dns"].pop("fake-ip-range", None)
    custom_rules = options.get("custom_rules", "")
    if not isinstance(custom_rules, str) or len(custom_rules) > 16000:
        raise ValueError("invalid rules")
    rules = []
    valid_targets = {group["name"] for group in config["proxy-groups"]} | {"DIRECT", "REJECT"}
    if preset in RULE_PRESETS or preset == "custom":
        valid_targets.update(chain["name"] for chain in chains if chain["enabled"])
    custom_icons = options.get("custom_icons", [])
    if not isinstance(custom_icons, list) or len(custom_icons) > 128:
        raise ValueError("invalid custom icons")
    groups_by_name = {group["name"]: group for group in config["proxy-groups"]}
    seen_icons = set()
    for icon in custom_icons:
        if not isinstance(icon, dict) or set(icon) != {"group", "url"}:
            raise ValueError("invalid custom icon")
        name, url = icon["group"], icon["url"]
        if not isinstance(name, str) or name not in groups_by_name or name in seen_icons or not isinstance(url, str) or len(url) > 2048 or any(ord(char) <= 32 or ord(char) > 126 for char in url):
            raise ValueError("invalid custom icon")
        try:
            parsed = urlsplit(url)
            if parsed.scheme.lower() != "https" or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.fragment or parsed.port == 0:
                raise ValueError()
        except ValueError:
            raise ValueError("invalid custom icon URL") from None
        seen_icons.add(name)
        groups_by_name[name]["icon"] = url
    for line in custom_rules.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [part.strip() for part in line.split(",")]
        if len(parts) not in (3, 4) or parts[0] not in {"DOMAIN", "DOMAIN-SUFFIX", "DOMAIN-KEYWORD", "IP-CIDR", "IP-CIDR6", "GEOSITE", "GEOIP"} or not parts[1] or parts[2] not in valid_targets or (len(parts) == 4 and (parts[3] != "no-resolve" or parts[0] not in {"IP-CIDR", "IP-CIDR6", "GEOIP"})):
            raise RuleValidationError("invalid custom rule")
        kind, value = parts[0], parts[1]
        if len(value) > 256 or any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise RuleValidationError("invalid custom rule")
        if kind in {"IP-CIDR", "IP-CIDR6"}:
            try:
                network = ipaddress.ip_network(value, strict=False)
            except ValueError:
                raise RuleValidationError("invalid custom rule") from None
            if network.version != (4 if kind == "IP-CIDR" else 6):
                raise RuleValidationError("invalid custom rule")
            parts[1] = str(network)
        elif any(char.isspace() for char in value) or "/" in value or ":" in value:
            raise RuleValidationError("invalid custom rule")
        else:
            parts[1] = value.lower()
        rules.append(",".join(parts))
    if len(rules) > 100:
        raise ValueError("too many rules")
    providers = validate_providers(options.get("rule_providers", []), valid_targets)
    if providers:
        config["rule-providers"] = {provider["name"]: {"type": "http", "behavior": provider["behavior"], "url": provider["url"], "path": f"./ruleset/{provider['name']}.{provider['format']}", "interval": provider["interval"], "format": provider["format"]} for provider in providers}
    config["rules"] = rules + [f"RULE-SET,{provider['name']},{provider['outbound']}" for provider in providers] + config["rules"]
    return yaml.safe_dump(config, allow_unicode=True, sort_keys=False).encode("utf-8")


def preview(payload):
    config = yaml.safe_load(generate(payload))
    return preview_config(config, payload.get("target", "mihomo"))


def diagnose_config(config, target="mihomo"):
    if target not in {"mihomo", "clash-meta-legacy", "generic"}:
        raise ValueError("invalid diagnostic target")
    diagnostics = []
    groups = config.get("proxy-groups", []) if isinstance(config.get("proxy-groups", []), list) else []
    proxies = config.get("proxies", []) if isinstance(config.get("proxies", []), list) else []
    rules = config.get("rules", []) if isinstance(config.get("rules", []), list) else []
    providers = config.get("rule-providers", {}) if isinstance(config.get("rule-providers", {}), dict) else {}
    def add(level, code, message, remedy):
        diagnostics.append({"level": level, "code": code, "message": message, "remedy": remedy})
    if not groups:
        add("warning", "no-policy-groups", "配置没有策略组；如果规则只使用内置策略，仍可能是有效的直连配置。", "确认规则去向符合目标客户端；需要选择节点时添加策略组。")
    if any(isinstance(group, dict) and not group.get("proxies") and not (group.get("use") or group.get("include-all") or group.get("include-all-proxies") or group.get("include-all-providers")) for group in groups):
        add("error", "empty-policy-group", "存在没有静态成员或动态成员来源的策略组。", "为该策略组添加节点、DIRECT/REJECT，或配置有效的 provider 来源。")
    if any(isinstance(group, dict) and (group.get("use") or group.get("include-all") or group.get("include-all-proxies") or group.get("include-all-providers")) for group in groups):
        add("warning", "dynamic-members", "部分策略组成员由客户端运行时加载，网页预览和静态成员检查无法完整展示。", "在目标客户端加载 provider 后再次检查策略组和节点数量。")
    protocol_names = sorted({str(proxy.get("type")) for proxy in proxies if isinstance(proxy, dict) and proxy.get("type")})
    legacy_protocols = {"anytls", "socks5-tls"}
    if target == "clash-meta-legacy" and any(name in legacy_protocols for name in protocol_names):
        names = ", ".join(name for name in protocol_names if name in legacy_protocols)
        add("warning", "legacy-protocol", f"配置包含旧版 Clash 可能不支持或行为不同的协议：{names}。", "使用 Mihomo/FlClash，或移除这些节点后再导出给旧版 Clash。")
    if any(isinstance(rule, str) and rule.split(",", 1)[0] in {"GEOSITE", "GEOIP", "RULE-SET"} for rule in rules):
        add("warning", "advanced-rules", "配置使用 GEOSITE、GEOIP 或 RULE-SET 规则，客户端需要对应资源或规则集支持。", "确认目标客户端已启用匹配资源，并检查资源下载和更新权限。")
    if providers:
        if any(isinstance(item, dict) and item.get("format") == "mrs" for item in providers.values()):
            add("warning", "mrs-rule-provider", "配置使用 MRS 规则集格式，部分旧客户端无法读取。", "优先使用 Mihomo/FlClash，或将规则集改为 YAML/TEXT。")
    dns = config.get("dns") if isinstance(config.get("dns"), dict) else {}
    if dns.get("enhanced-mode") == "fake-ip":
        add("warning", "fake-ip", "DNS 使用 fake-ip，客户端需要支持 fake-ip 并正确处理排除域名。", "在目标客户端验证 DNS、局域网域名和需要真实地址的应用。")
    if config.get("tun") or config.get("listeners"):
        add("warning", "runtime-features", "配置包含 TUN 或 listeners 等运行时功能，网页结构检查不能证明权限、路由和流量行为。", "在目标客户端以所需权限启动，并实测 DNS、TCP/UDP 和系统路由。")
    if not proxies and not any(isinstance(group, dict) and (group.get("use") or group.get("include-all") or group.get("include-all-proxies") or group.get("include-all-providers")) for group in groups):
        add("warning", "no-proxies", "配置没有内置节点，策略组默认只能使用 DIRECT/REJECT。", "导入节点或配置 proxy-provider 后再用于代理流量。")
    return {"target": target, "diagnostics": diagnostics}


def preview_config(config, target="mihomo"):
    protocols = {}
    for node in config.get("proxies", []):
        kind = str(node.get("type", "unknown"))
        protocols[kind] = protocols.get(kind, 0) + 1
    groups = []
    for group in config.get("proxy-groups", []):
        members = group.get("proxies", [])
        members = [member for member in members if isinstance(member, str)] if isinstance(members, list) else []
        name = group.get("name")
        kind = group.get("type", "select")
        icon = group.get("icon", "")
        groups.append({"name": name if isinstance(name, str) and name else "未命名策略组", "type": kind if isinstance(kind, str) else "unknown", "count": len(members), "hidden": group.get("hidden") is True, "members": members, "icon": icon if isinstance(icon, str) and (icon.startswith("https://") or icon.startswith("data:image/")) else "", "dynamic": bool(group.get("use") or group.get("include-all") or group.get("include-all-proxies") or group.get("include-all-providers"))})
    providers = config.get("rule-providers", {})
    return {"node_count": len(config.get("proxies", [])), "protocols": protocols, "groups": groups, "rules": config.get("rules", []), "provider_count": len(providers) if isinstance(providers, dict) else 0, "target": target, "diagnostics": diagnose_config(config, target)["diagnostics"]}


def import_config(payload):
    text = payload.get("content")
    if not isinstance(text, str) or not text.strip() or len(text.encode("utf-8")) > MAX_REQUEST:
        raise ValueError("invalid configuration")
    config = safe_yaml.load(text, strict_import=True)
    validate_import(config)
    return config


def validate_import(config):
    if not isinstance(config, dict) or not all(isinstance(key, str) for key in config):
        raise ValueError("configuration must be a mapping")
    if not any(key in config for key in ("proxies", "proxy-providers", "proxy-groups", "rules", "dns", "mixed-port", "port")):
        raise ValueError("not a Mihomo configuration")
    for key in ("proxies", "proxy-groups", "rules"):
        if key in config and not isinstance(config[key], list):
            raise ValueError("invalid configuration section")
    if "dns" in config and not isinstance(config["dns"], dict):
        raise ValueError("invalid DNS section")
    if any(not isinstance(item, dict) for item in config.get("proxies", []) + config.get("proxy-groups", [])) or any(not isinstance(item, str) for item in config.get("rules", [])):
        raise ValueError("invalid configuration entries")
    def json_types(value):
        if isinstance(value, dict):
            return all(isinstance(key, str) and json_types(item) for key, item in value.items())
        if isinstance(value, list):
            return all(json_types(item) for item in value)
        if type(value) is int:
            return abs(value) <= 9007199254740991
        return value is None or type(value) in (str, float, bool)
    if not json_types(config):
        raise ValueError("unsupported YAML values")
    json.dumps(config, ensure_ascii=False, allow_nan=False)


class LimitedHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, handler, max_concurrent=MAX_CONCURRENT, request_timeout=REQUEST_TIMEOUT):
        if type(max_concurrent) is not int or max_concurrent < 1 or request_timeout <= 0:
            raise ValueError("invalid server limits")
        self.request_timeout = request_timeout
        self.slots = threading.BoundedSemaphore(max_concurrent)
        super().__init__(address, handler)

    def process_request(self, request, client_address):
        request.settimeout(self.request_timeout)
        if not self.slots.acquire(blocking=False):
            try:
                request.sendall(b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n")
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        # Request payloads and credentials must not enter exception logs.
        pass


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, status, content, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; img-src https: data:; connect-src 'self' https:; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        if self.path.startswith('/sub/') or self.path.startswith('/s/'):
            try:
                if self.path.startswith('/s/'):
                    if short_store is None:
                        raise SubscriptionLinkError("short links unavailable")
                    token = short_store.resolve(self.path[len('/s/'):])
                else:
                    token = self.path[len('/sub/'):]
                link = decode_link(token)
                if link['version'] == 3:
                    deadline = time.monotonic() + FETCH_TIMEOUT
                    sources = []
                    size = 0
                    for url in link['urls']:
                        data = fetch_subscription(url, deadline=deadline)
                        size += len(data)
                        if size > MAX_REQUEST:
                            raise FetchError('combined subscription sources too large')
                        sources.append(data.decode('utf-8-sig'))
                    result = generate({'mode':'nodes', 'preset':link['preset'], 'sources':sources, 'options':link['options']})
                else:
                    content = fetch_subscription(link['url']).decode('utf-8-sig')
                    result = generate({'mode':'nodes', 'preset':link['preset'], 'content':content, 'options':link['options']})
            except (SubscriptionLinkError, FetchError, ValueError, TypeError, KeyError, UnicodeError, yaml.YAMLError):
                return self.respond(400, b'{"error":"subscription_unavailable"}', 'application/json')
            except Exception:
                return self.respond(500, b'{"error":"subscription_unavailable"}', 'application/json')
            return self.respond(200, result, 'application/yaml; charset=utf-8')
        if self.path == "/api/options":
            body = json.dumps({"services": SERVICE_NAMES, "regions": REGION_NAMES, "presets": RULE_PRESETS, "icon_sets": list(ICON_SETS), "icon_choices": [{"name": group + ' · ' + ICON_SETS[collection]['name'], "url": ICON_SETS[collection]['base_url'] + filename} for collection, files in _ICON_FILES.items() for group, filename in files.items()], "dns_presets": list(DNS_PRESETS)}, ensure_ascii=False).encode("utf-8")
            return self.respond(200, body, "application/json; charset=utf-8")
        files = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"), "/import-editor.js": ("import-editor.js", "text/javascript; charset=utf-8"), "/backup.js": ("backup.js", "text/javascript; charset=utf-8"), "/ui.js": ("ui.js", "text/javascript; charset=utf-8"), "/subscriptions.js": ("subscriptions.js", "text/javascript; charset=utf-8"), "/style.css": ("style.css", "text/css; charset=utf-8"), "/healthz": (None, "text/plain; charset=utf-8")}
        if self.path not in files:
            return self.respond(404, b"Not found", "text/plain")
        name, kind = files[self.path]
        self.respond(200, (ROOT / name).read_bytes() if name else b"ok", kind)

    def do_POST(self):
        if self.path not in {"/api/generate", "/api/nodes", "/api/chain-nodes", "/api/preview", "/api/diagnose", "/api/fetch-subscription", "/api/short-link", "/api/short-link-revoke", "/api/import-parse", "/api/import-preview", "/api/import-export"}:
            return self.respond(404, b"Not found", "text/plain")
        try:
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit() or self.headers.get("Transfer-Encoding"):
                return self.respond(400, b'{"error":"invalid_request"}', "application/json")
            if self.headers.get_content_type() != "application/json":
                return self.respond(415, b'{"error":"unsupported_content_type"}', "application/json")
            size = int(lengths[0])
            if size <= 0 or size > MAX_REQUEST:
                return self.respond(413, b'{"error":"input_too_large"}', "application/json")
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict):
                raise ValueError("request must be an object")
            if self.path == "/api/import-parse":
                content = json.dumps({"config": import_config(payload)}, ensure_ascii=False, allow_nan=False).encode("utf-8")
            elif self.path == "/api/diagnose":
                config = payload.get("config")
                validate_import(config)
                content = json.dumps(diagnose_config(config, payload.get("target", "mihomo")), ensure_ascii=False).encode("utf-8")
            elif self.path in {"/api/import-preview", "/api/import-export"}:
                config = payload.get("config")
                validate_import(config)
                content = (json.dumps(preview_config(config, payload.get("target", "mihomo")), ensure_ascii=False).encode("utf-8") if self.path == "/api/import-preview" else yaml.safe_dump(config, allow_unicode=True, sort_keys=False).encode("utf-8"))
            elif self.path == "/api/short-link":
                if short_store is None:
                    raise ValueError("short links unavailable")
                if set(payload) == {"token"}:
                    content = json.dumps({"id": short_store.create(payload["token"])}).encode("utf-8")
                elif set(payload) == {"token", "managed"} and payload['managed'] is True:
                    identifier, revoke_key = short_store.create_managed(payload['token'])
                    content = json.dumps({"id": identifier, "revoke_key": revoke_key}).encode("utf-8")
                else:
                    raise ValueError("invalid short link request")
            elif self.path == "/api/short-link-revoke":
                if short_store is None or set(payload) != {"id", "revoke_key"}:
                    raise ValueError("invalid revocation")
                short_store.revoke(payload['id'], payload['revoke_key'])
                content = b'{"revoked":true}'
            elif self.path == "/api/fetch-subscription":
                if set(payload) != {"url"}:
                    raise FetchError("invalid subscription request")
                content = fetch_subscription(payload["url"])
                content.decode("utf-8-sig")
            elif self.path == "/api/nodes":
                nodes = parse_nodes(payload.get("sources", payload.get("content")))
                content = json.dumps({"nodes": [{"id": node["_node_id"], "index": index, "name": node["name"], "type": node.get("type", ""), "network": node.get("network", "")} for index, node in enumerate(nodes)]}, ensure_ascii=False).encode("utf-8")
            elif self.path == "/api/preview":
                content = json.dumps(preview(payload), ensure_ascii=False).encode("utf-8")
            elif self.path == "/api/chain-nodes":
                content = json.dumps({"nodes": generate(payload, node_choices=True)}, ensure_ascii=False).encode("utf-8")
            else:
                content = generate(payload)
        except FetchError:
            return self.respond(400, b'{"error":"subscription_fetch_failed"}', "application/json")
        except RuleValidationError:
            return self.respond(400, b'{"error":"invalid_custom_rule"}', "application/json")
        except (ValueError, TypeError, KeyError, UnicodeError, yaml.YAMLError):
            return self.respond(400, b'{"error":"invalid_input"}', "application/json")
        except Exception:
            return self.respond(500, b'{"error":"generation_failed"}', "application/json")
        kind = "text/plain; charset=utf-8" if self.path == "/api/fetch-subscription" else "application/json; charset=utf-8" if self.path in {"/api/nodes", "/api/chain-nodes", "/api/preview", "/api/diagnose", "/api/short-link", "/api/short-link-revoke", "/api/import-parse", "/api/import-preview"} else "application/yaml; charset=utf-8"
        self.respond(200, content, kind)


if __name__ == "__main__":
    LimitedHTTPServer((os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8081"))), Handler).serve_forever()
