"""Bounded Loon native settings; declarations are never fetched or executed here."""
from __future__ import annotations

import base64
import ipaddress
import re
import urllib.parse


def text(value, label, *, empty=False, spaces=False, limit=2048):
    if (not isinstance(value, str) or len(value) > limit or value != value.strip()
            or (not empty and not value) or any(ord(c) < 32 or ord(c) == 127 for c in value)
            or (not spaces and any(c.isspace() for c in value))):
        raise ValueError(f"Loon {label} is invalid")
    return value


def atom(value, label, *, empty=False, spaces=True):
    value = text(value, label, empty=empty, spaces=spaces)
    if any(c in value for c in ',="\\'):
        raise ValueError(f"Loon {label} contains a delimiter")
    return value


def url(value, label, schemes=("https",)):
    value = text(value, label)
    try:
        parsed = urllib.parse.urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise ValueError(f"Loon {label} is invalid") from exc
    if (parsed.scheme not in schemes or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.fragment or port == 0 or any(c in value for c in ',\\"')):
        raise ValueError(f"Loon {label} requires a valid URL without credentials or fragment")
    return value


def array(value, label, limit=64):
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError(f"Loon {label} must be an array of at most {limit} items")
    return value


def obj(value, label, keys):
    if not isinstance(value, dict) or set(value) - set(keys):
        raise ValueError(f"Loon {label} has unsupported fields")
    return value


def boolean(value, label):
    if type(value) is not bool:
        raise ValueError(f"Loon {label} must be a boolean")
    return value


def integer(value, label, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"Loon {label} must be between {low} and {high}")
    return value


def resource(entry, *, policy=False):
    obj(entry, "resource", {"url", "tag", "enabled", "img_url"} | ({"outbound"} if policy else set()))
    result = {"url": url(entry.get("url"), "resource URL"),
              "tag": atom(entry.get("tag", ""), "resource tag", empty=True),
              "enabled": boolean(entry.get("enabled", True), "resource enabled")}
    if "img_url" in entry:
        if not isinstance(entry["img_url"], str):
            raise ValueError("Loon resource image must be a string")
        if entry["img_url"]:
            result["img_url"] = url(entry["img_url"], "resource image")
    if policy and "outbound" in entry:
        result["outbound"] = atom(entry["outbound"], "resource policy")
    return result


def normalize_settings(value):
    value = obj(value, "settings", {"general", "hosts", "scripts", "remote_scripts", "remote_rewrites",
                                   "rewrite_local", "mitm", "group_algorithm", "group_interval", "group_tolerance"})
    result = {"general": {}, "hosts": [], "scripts": [], "remote_scripts": [], "remote_rewrites": [],
              "rewrite_local": [], "mitm": {}, "group_algorithm": value.get("group_algorithm", "pcc"),
              "group_interval": integer(value.get("group_interval", 300), "group interval", 30, 86400),
              "group_tolerance": integer(value.get("group_tolerance", 50), "group tolerance", 0, 10000)}
    if result["group_algorithm"] not in ("pcc", "random", "round-robin"):
        raise ValueError("Loon group_algorithm must be pcc, random, or round-robin")
    bools = {"ipv6", "allow-wifi-access", "disable-stun", "allow-udp-proxy", "sni-sniffing",
             "disconnect-on-policy-change"}
    numbers = {"test-timeout": (1, 60), "switch-node-after-failure-times": (1, 100),
               "wifi-access-http-port": (1, 65535), "wifi-access-socks5-port": (1, 65535)}
    urls = {"proxy-test-url": ("http", "https"), "internet-test-url": ("http", "https"),
            "geoip-url": ("https",), "ipasn-url": ("https",), "resource-parser": ("https",)}
    lists = {"bypass-tun", "skip-proxy", "real-ip", "force-http-engine-hosts", "disable-udp-ports"}
    dns = {"doh-server": ("https",), "doq-server": ("quic",), "doh3-server": ("h3",)}
    enums = {"interface-mode": {"auto", "cellular", "performace", "balance"},
             "ip-mode": {"ipv4-only", "ipv6-only", "ipv4-preferred", "ipv6-preferred"},
             "udp-fallback-mode": {"DIRECT", "REJECT"},
             "dns-reject-mode": {"LoopbackIP", "NXDOMAIN"}, "domain-reject-mode": {"DNS", "HTTP"}}
    general = obj(value.get("general", {}), "general", bools | set(numbers) | set(urls) | lists | set(dns) | set(enums))
    for key, raw in general.items():
        if key in bools:
            result["general"][key] = boolean(raw, key)
        elif key in numbers:
            result["general"][key] = integer(raw, key, *numbers[key])
        elif key in urls:
            result["general"][key] = url(raw, key, urls[key])
        elif key in enums:
            if not isinstance(raw, str) or raw not in enums[key]:
                raise ValueError(f"Loon {key} is invalid")
            result["general"][key] = raw
        else:
            values = array(raw, key)
            result["general"][key] = [url(item, key, dns[key]) if key in dns else atom(item, key, spaces=False) for item in values]
            if not values or len(set(result["general"][key])) != len(values):
                raise ValueError(f"Loon {key} must be nonempty and unique")
            if key == "disable-udp-ports":
                for item in values:
                    if not re.fullmatch(r"[0-9]{1,5}", item) or not 1 <= int(item) <= 65535:
                        raise ValueError("Loon disabled UDP port is invalid")
    seen_hosts = set()
    for entry in array(value.get("hosts", []), "hosts"):
        obj(entry, "host", {"match", "value"})
        match = atom(entry.get("match"), "host match", spaces=True)
        if match.startswith(("#", ";", "[")) or (not match.startswith("ssid:") and any(c.isspace() for c in match)):
            raise ValueError("Loon host match is invalid")
        if match in seen_hosts:
            raise ValueError("Loon host matches must be unique")
        target = text(entry.get("value"), "host value")
        if any(c in target for c in ',="\\'):
            raise ValueError("Loon host value contains a delimiter")
        if target.startswith("server:"):
            resolver = target[7:]
            if resolver != "system":
                if resolver.startswith("https://"):
                    url(resolver, "host resolver")
                else:
                    try:
                        ipaddress.ip_address(resolver)
                    except ValueError as exc:
                        raise ValueError("Loon host resolver requires system, IP, or DoH URL") from exc
        elif any(c in target for c in "/?#") or target.startswith("["):
            raise ValueError("Loon host target requires an IP or hostname")
        result["hosts"].append({"match": match, "value": target})
        seen_hosts.add(match)
    for key in ("remote_scripts", "remote_rewrites"):
        result[key] = [resource(entry) for entry in array(value.get(key, []), key, 32)]
    for entry in array(value.get("scripts", []), "scripts"):
        obj(entry, "script", {"type", "pattern", "schedule", "url", "tag", "enabled", "timeout",
                              "requires_body", "binary_body_mode", "argument"})
        kind = entry.get("type")
        if kind not in ("http-request", "http-response", "cron", "network-changed", "generic"):
            raise ValueError("Loon script type is invalid")
        item = {"type": kind, "url": url(entry.get("url"), "script URL"),
                "tag": atom(entry.get("tag", ""), "script tag", empty=True),
                "enabled": boolean(entry.get("enabled", True), "script enabled"),
                "timeout": integer(entry.get("timeout", 10 if kind.startswith("http-") else 200), "script timeout", 1, 600)}
        if kind.startswith("http-"):
            item["pattern"] = text(entry.get("pattern"), "script pattern")
            if entry.get("schedule") is not None:
                raise ValueError("Loon HTTP scripts cannot have a schedule")
            for key in ("requires_body", "binary_body_mode"):
                item[key] = boolean(entry.get(key, False), key)
        elif kind == "cron":
            schedule = text(entry.get("schedule"), "cron schedule", spaces=True)
            if not re.fullmatch(r"[0-9*/?, -]+", schedule) or len(schedule.split()) not in (5, 6):
                raise ValueError("Loon cron requires five or six fields")
            item["schedule"] = schedule
        if not kind.startswith("http-") and any(key in entry for key in ("pattern", "requires_body", "binary_body_mode")):
            raise ValueError("Loon non-HTTP scripts cannot have HTTP options")
        if kind not in ("cron", "http-request", "http-response") and "schedule" in entry:
            raise ValueError("Loon script type cannot have a schedule")
        if "argument" in entry:
            argument = text(entry["argument"], "script argument", empty=True, spaces=True)
            if '"' in argument or "\\" in argument:
                raise ValueError("Loon script argument cannot contain quotes or backslashes")
            item["argument"] = argument
        result["scripts"].append(item)
    for line in array(value.get("rewrite_local", []), "rewrite_local"):
        line = text(line, "rewrite", spaces=True)
        parts = line.split()
        if len(parts) < 2 or parts[0].startswith(("#", ";", "[")):
            raise ValueError("Loon rewrite requires a pattern and action")
        action = parts[1]
        arity = {"302": 3, "307": 3, "header": 3, "reject": 2, "reject-200": 2,
                 "reject-img": 2, "reject-dict": 2, "reject-array": 2, "header-del": 3}
        if action in ("header-add", "header-replace"):
            valid = len(parts) >= 4
        else:
            valid = action in arity and len(parts) == arity[action]
        if not valid:
            raise ValueError("Loon rewrite action or arguments are invalid")
        result["rewrite_local"].append(line)
    mitm = obj(value.get("mitm", {}), "MITM", {"enabled", "hostname", "skip_server_cert_verify", "ca_p12", "ca_passphrase"})
    if mitm:
        hosts = [atom(host, "MITM hostname", spaces=False) for host in array(mitm.get("hostname", []), "MITM hostname", 256)]
        result["mitm"] = {"enabled": boolean(mitm.get("enabled", False), "MITM enabled"), "hostname": hosts,
                          "skip_server_cert_verify": boolean(mitm.get("skip_server_cert_verify", False), "MITM certificate verification")}
        for key in ("ca_p12", "ca_passphrase"):
            if key in mitm:
                raw = text(mitm[key], f"MITM {key}", empty=True, spaces=True, limit=65536)
                if any(c in raw for c in ',"\\'):
                    raise ValueError(f"Loon MITM {key} contains a delimiter")
                if key == "ca_p12" and raw:
                    try:
                        base64.b64decode(raw, validate=True)
                    except ValueError as exc:
                        raise ValueError("Loon MITM certificate must be base64") from exc
                result["mitm"][key] = raw
    return result


def literal(value):
    return str(value).lower() if type(value) is bool else str(value)


def quote(value):
    raw = text(str(value), "node value", empty=True, spaces=True)
    if '"' in raw or "\\" in raw:
        raise ValueError("Loon node value cannot contain quotes or backslashes")
    return '"' + raw + '"' if any(c.isspace() or c in ",=#;" for c in raw) else raw


def render_node(item):
    """Map canonical node fields to the current official [Proxy] syntax."""
    kind = item.get("type")
    name = atom(item.get("name"), "node name")
    if name.startswith(("#", ";", "[")):
        raise ValueError("Loon node name starts with a section or comment marker")
    server = atom(item.get("server"), "node server", spaces=False)
    port = integer(item.get("port"), "node port", 1, 65535)
    base = {"name", "type", "server", "port", "udp", "fast-open", "tfo", "block-quic", "ip-mode", "server-dns"}
    tls = {"tls", "sni", "servername", "skip-cert-verify", "client-fingerprint", "alpn",
           "fingerprint_sha256", "tls-cert-sha256", "tls-pubkey-sha256", "reality-opts"}
    transports = {"network", "ws-opts", "http-opts", "xhttp-opts"}
    shadow = {"shadow-tls-password", "shadow-tls-sni", "shadow-tls-version", "udp-port"}
    per_kind = {
        "ss": {"cipher", "password", "plugin", "plugin-opts", "udp-over-tcp"} | shadow,
        "ssr": {"cipher", "password", "protocol", "protocol-param", "obfs", "obfs-param"} | shadow,
        "http": tls | {"username", "password"},
        "socks5": tls | {"username", "password"} | shadow,
        "vmess": tls | transports | {"uuid", "cipher", "alterId"} | shadow,
        "vless": tls | transports | {"uuid", "flow", "encryption"} | shadow,
        "trojan": tls | transports | {"password"},
        "anytls": tls | {"password", "idle-session-timeout", "max-stream-count"},
        "hysteria2": tls | {"password", "obfs", "obfs-password", "ports", "hop-interval", "down"},
        "snell": {"psk", "version", "obfs-opts"},
        "wireguard": {"private-key", "public-key", "pre-shared-key", "ip", "ipv6", "allowed-ips", "reserved", "mtu", "persistent-keepalive", "dns", "peers"},
    }
    if kind not in per_kind:
        raise ValueError(f"Loon output does not support protocol: {kind}")
    extras = set(item) - base - per_kind[kind]
    if extras:
        raise ValueError(f"Loon {kind} node has unsupported fields: {', '.join(sorted(extras))}")
    options = []
    def opt(key, raw):
        options.append(key + "=" + quote(literal(raw)))
    def credential(key):
        return quote(text(item.get(key), f"{kind} {key}", spaces=True))
    if kind in {"ss", "ssr"}:
        cipher = atom(item.get("cipher"), "cipher", spaces=False)
        stream_ciphers = {"rc4", "rc4-md5", "aes-128-cfb", "aes-192-cfb", "aes-256-cfb", "aes-128-ctr",
                          "aes-192-ctr", "aes-256-ctr", "bf-cfb", "camellia-128-cfb", "camellia-192-cfb",
                          "camellia-256-cfb", "salsa20", "chacha20", "chacha20-ietf"}
        ciphers = stream_ciphers | ({"none", "rc4-md5-6"} if kind == "ssr" else {
            "2022-blake3-aes-128-gcm", "2022-blake3-aes-256-gcm", "aes-128-gcm", "aes-192-gcm",
            "aes-256-gcm", "chacha20-ietf-poly1305", "xchacha20-ietf-poly1305", "cast5-cfb",
            "des-cfb", "idea-cfb", "rc2-cfb", "seed-cfb"})
        if cipher not in ciphers:
            raise ValueError(f"Loon {kind} cipher is unsupported")
        fields = ["Shadowsocks" if kind == "ss" else "ShadowsocksR", server, port, cipher, credential("password")]
        if kind == "ss":
            if item.get("plugin") or item.get("plugin-opts"):
                obfs = obj(item.get("plugin-opts", {}), "Shadowsocks obfs", {"mode", "host", "uri"})
                if item.get("plugin") != "obfs" or obfs.get("mode") not in ("http", "tls"):
                    raise ValueError("Loon Shadowsocks only supports http/tls obfs")
                for old, new in (("mode", "obfs-name"), ("host", "obfs-host"), ("uri", "obfs-uri")):
                    if old in obfs:
                        opt(new, obfs[old])
        else:
            for key in ("protocol", "obfs"):
                opt(key, atom(item.get(key), key))
            if item["protocol"] not in {"origin", "auth_chain_a", "auth_chain_b", "auth_aes128_md5",
                                        "auth_aes128_sha1", "auth_sha1_v4", "auth_sha1_v2", "auth_sha1"}:
                raise ValueError("Loon SSR protocol is unsupported")
            if item["obfs"] not in {"plain", "tls1.2_ticket_auth", "http_simple", "http_post"}:
                raise ValueError("Loon SSR obfs is unsupported")
            for key in ("protocol-param", "obfs-param"):
                if key in item:
                    opt(key, item[key])
    elif kind in {"http", "socks5"}:
        fields = [("https" if item.get("tls") else "http") if kind == "http" else "socks5", server, port]
        if item.get("username") or item.get("password"):
            fields.extend([quote(item.get("username", "")), quote(item.get("password", ""))])
        if kind == "socks5":
            opt("over-tls", boolean(item.get("tls", False), "SOCKS TLS"))
    elif kind in {"vmess", "vless", "trojan"}:
        fields = [{"vmess": "vmess", "vless": "VLESS", "trojan": "trojan"}[kind], server, port]
        if kind == "vmess":
            cipher = item.get("cipher", "auto")
            # The shared VMess URI parser uses the Xray spelling.
            cipher = {"chacha20-poly1305": "chacha20-ietf-poly1305"}.get(cipher, cipher)
            if cipher not in ("none", "auto", "aes-128-cfb", "aes-128-gcm", "chacha20-ietf-poly1305"):
                raise ValueError("Loon VMess cipher is unsupported")
            fields.append(cipher)
        fields.append(credential("password" if kind == "trojan" else "uuid"))
        transport = item.get("network") or "tcp"
        if transport not in ("tcp", "ws", "http", "xhttp"):
            raise ValueError(f"Loon {kind} transport is unsupported")
        if kind == "trojan" and transport == "http":
            raise ValueError("Loon Trojan HTTP transport is WebSocket compatibility syntax; cannot preserve raw HTTP")
        opt("transport", transport)
        if kind == "vmess":
            aid = integer(item.get("alterId", 0), "VMess alterId", 0, 65535)
            if transport == "xhttp" and aid != 0:
                raise ValueError("Loon VMess XHTTP requires alterId=0")
            opt("alterId", aid)
        if kind == "vless":
            if item.get("encryption", "none") not in ("none", ""):
                raise ValueError("Loon VLESS encryption is unsupported")
            flow = item.get("flow")
            if flow:
                if flow != "xtls-rprx-vision" or transport != "tcp" or not item.get("tls"):
                    raise ValueError("Loon Vision requires TCP and TLS or Reality")
                opt("flow", flow)
        for key, expected in (("ws-opts", "ws"), ("http-opts", "http"), ("xhttp-opts", "xhttp")):
            if key in item and transport != expected:
                raise ValueError("Loon transport options do not match the transport")
        key = {"ws": "ws-opts", "http": "http-opts", "xhttp": "xhttp-opts"}.get(transport)
        if key:
            opts = obj(item.get(key, {}), key, {"path", "headers", "method"} if transport == "http" else {"path", "headers", "host", "mode"} if transport == "xhttp" else {"path", "headers"})
            if transport == "http" and opts.get("method", "GET") != "GET":
                raise ValueError("Loon HTTP only supports GET")
            headers = obj(opts.get("headers", {}), "transport headers", {"Host"} if transport != "xhttp" else opts.get("headers", {}).keys() if isinstance(opts.get("headers", {}), dict) else set())
            path = opts.get("path", "/")
            host = opts.get("host", headers.get("Host", ""))
            for label, raw in (("path", path), ("host", host)):
                if isinstance(raw, list):
                    if len(raw) != 1:
                        raise ValueError("Loon requires a single path and host")
                    raw = raw[0]
                if not isinstance(raw, str):
                    raise ValueError("Loon HTTP path and host must be strings")
                if raw:
                    opt(label, text(raw, label, spaces=True))
            if transport == "xhttp":
                mode = opts.get("mode", "auto")
                if mode not in ("auto", "packet-up", "stream-up", "stream-one"):
                    raise ValueError("Loon XHTTP mode is invalid")
                opt("xhttp-mode", mode)
                for header, value in headers.items():
                    if header != "Host":
                        header = atom(header, "XHTTP header name", spaces=False)
                        if ":" in header:
                            raise ValueError("Loon XHTTP header name is invalid")
                        opt("xhttp-header", header + ": " + text(value, "XHTTP header value", spaces=True))
        if kind != "trojan":
            opt("over-tls", boolean(item.get("tls", False), "TLS enabled"))
    elif kind in {"anytls", "hysteria2", "snell"}:
        fields = [{"anytls": "AnyTLS", "hysteria2": "Hysteria2", "snell": "Snell"}[kind], server, port, credential("psk" if kind == "snell" else "password")]
        if kind == "snell":
            version = item.get("version", 4)
            if type(version) is not int or version not in (4, 5):
                raise ValueError("Loon Snell only supports v4/v5")
            opt("version", version)
            obfs = obj(item.get("obfs-opts", {}), "Snell obfs", {"mode", "host", "uri"})
            if obfs:
                if obfs.get("mode") != "http":
                    raise ValueError("Loon Snell only supports HTTP obfs")
                opt("obfs", "http")
                for key in ("host", "uri"):
                    if key in obfs:
                        opt("obfs-" + key, obfs[key])
        if kind == "hysteria2":
            if item.get("obfs") not in (None, "", "salamander"):
                raise ValueError("Loon Hysteria2 only supports salamander obfs")
            if bool(item.get("obfs")) != bool(item.get("obfs-password")):
                raise ValueError("Loon Hysteria2 obfs requires both mode and password")
            if item.get("obfs"):
                opt("salamander-password", item["obfs-password"])
            if "ports" in item:
                ports = text(item["ports"], "Hysteria2 ports")
                for part in ports.split(","):
                    bounds = part.replace("-", ":").split(":")
                    if len(bounds) not in (1, 2) or any(not p.isdecimal() or not 1 <= int(p) <= 65535 for p in bounds) or int(bounds[0]) > int(bounds[-1]):
                        raise ValueError("Loon Hysteria2 port range is invalid")
                opt("server-ports", ports.replace("-", ":"))
            if "hop-interval" in item:
                opt("hop-interval", integer(item["hop-interval"], "Hysteria2 hop interval", 1, 86400))
            if "down" in item:
                opt("download-bandwidth", integer(item["down"], "download bandwidth", 1, 1000000))
        if kind == "anytls":
            for key in ("idle-session-timeout", "max-stream-count"):
                if key in item:
                    opt(key, integer(int(item[key]) if isinstance(item[key], str) and item[key].isdecimal() else item[key], key, 1, 65535))
    else:
        return render_wireguard(item)
    if shadow.intersection(item):
        if not item.get("shadow-tls-password") or not item.get("shadow-tls-sni"):
            raise ValueError("Loon ShadowTLS requires password and SNI")
        if item.get("tls") or item.get("reality-opts") or item.get("plugin") or (kind == "ssr" and item.get("obfs") != "plain"):
            raise ValueError("Loon ShadowTLS cannot be combined with TLS, Reality, or obfs")
        if kind in {"vmess", "vless"} and (item.get("network") or "tcp") != "tcp":
            raise ValueError("Loon ShadowTLS requires TCP")
        version = item.get("shadow-tls-version", 3)
        if type(version) is not int or version not in (2, 3):
            raise ValueError("Loon ShadowTLS version must be 2 or 3")
        opt("shadow-tls-password", item["shadow-tls-password"])
        opt("shadow-tls-sni", atom(item["shadow-tls-sni"], "ShadowTLS SNI", spaces=False))
        opt("shadow-tls-version", version)
        if "udp-port" in item:
            opt("udp-port", integer(item["udp-port"], "ShadowTLS UDP port", 1, 65535))
    if "udp-over-tcp" in item:
        opt("udp-over-tcp", boolean(item["udp-over-tcp"], "UDP over TCP"))
    tls_enabled = kind in {"trojan", "anytls", "hysteria2"} or item.get("tls") is True
    if "tls" in item and type(item["tls"]) is not bool:
        raise ValueError("Loon TLS enabled must be a boolean")
    if kind in {"trojan", "anytls", "hysteria2"} and item.get("tls") is False:
        raise ValueError(f"Loon {kind} requires TLS")
    if not tls_enabled and any(item.get(key) for key in ("alpn", "skip-cert-verify", "fingerprint_sha256", "tls-cert-sha256", "tls-pubkey-sha256")):
        raise ValueError("Loon node has TLS options without TLS")
    for key in ("sni", "servername"):
        if key in item and item[key]:
            if not tls_enabled:
                raise ValueError("Loon node has TLS options without TLS")
            if key == "servername" and item.get("sni") and item["sni"] != item[key]:
                raise ValueError("Loon node has conflicting SNI")
            if key == "sni" or not item.get("sni"):
                opt("sni", atom(item[key], "SNI", spaces=False))
    if "skip-cert-verify" in item:
        insecure = boolean(item["skip-cert-verify"], "skip certificate verify")
        if insecure and not tls_enabled:
            raise ValueError("Loon node has TLS options without TLS")
        opt("skip-cert-verify", insecure)
    if item.get("client-fingerprint"):
        if not tls_enabled:
            raise ValueError("Loon TLS profile requires TLS")
        opt("tls-profile", item["client-fingerprint"])
    for key in ("fingerprint_sha256", "tls-cert-sha256", "tls-pubkey-sha256"):
        if item.get(key):
            fingerprint = item[key]
            if not isinstance(fingerprint, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", fingerprint.replace(":", "")):
                raise ValueError("Loon TLS fingerprint must contain 32 hexadecimal bytes")
            opt("tls-cert-sha256" if key == "fingerprint_sha256" else key, fingerprint.replace(":", ""))
    if "alpn" in item and item["alpn"]:
        alpns = array(item["alpn"], "ALPN", 8)
        opt("alpn", ",".join(atom(x, "ALPN", spaces=False) for x in alpns))
    if item.get("reality-opts"):
        reality = obj(item["reality-opts"], "Reality", {"public-key", "short-id"})
        if not tls_enabled or kind not in {"vless", "vmess", "trojan", "anytls"} or item.get("skip-cert-verify"):
            raise ValueError("Loon Reality requires a supported TLS protocol without insecure verification")
        public_key = atom(reality.get("public-key"), "Reality public key", spaces=False)
        try:
            decoded = base64.b64decode(public_key + "=" * (-len(public_key) % 4), altchars=b"-_", validate=True)
            if len(decoded) != 32:
                raise ValueError()
        except ValueError as exc:
            raise ValueError("Loon Reality public key must encode 32 bytes") from exc
        short_id = reality.get("short-id", "")
        if not isinstance(short_id, str) or not re.fullmatch(r"(?:[0-9a-fA-F]{2}){0,8}", short_id):
            raise ValueError("Loon Reality short ID must contain at most eight hexadecimal bytes")
        opt("public-key", public_key)
        opt("short-id", short_id)
    for key in ("udp", "block-quic"):
        if key in item:
            opt(key, boolean(item[key], key))
    if "fast-open" in item or "tfo" in item:
        if "fast-open" in item and "tfo" in item and item["fast-open"] != item["tfo"]:
            raise ValueError("Loon conflicting fast-open values")
        opt("fast-open", boolean(item.get("fast-open", item.get("tfo")), "fast open"))
    elif kind in {"ss", "ssr", "hysteria2"}:
        opt("fast-open", False)
    if "ip-mode" in item:
        if item["ip-mode"] not in ("v4-only", "v6-only", "prefer-v4", "prefer-v6", "dual"):
            raise ValueError("Loon node IP mode is invalid")
        opt("ip-mode", item["ip-mode"])
    if "server-dns" in item:
        servers = array(item["server-dns"], "node DNS", 8)
        if not servers:
            raise ValueError("Loon node DNS must not be empty")
        normalized = []
        for dns in servers:
            try:
                normalized.append(str(ipaddress.ip_address(dns)))
            except (ValueError, TypeError):
                normalized.append(url(dns, "node DNS URL", ("https", "h3", "quic")))
        opt("server-dns", ",".join(normalized))
    return name + " = " + ",".join(str(x) for x in fields + options)


def render_wireguard_peer(item):
    obj(item, "WireGuard peer", {"public-key", "pre-shared-key", "allowed-ips", "reserved", "server", "port"})
    for key in ("public-key", "pre-shared-key"):
        if item.get(key) or key == "public-key":
            try:
                if len(base64.b64decode(item.get(key, ""), validate=True)) != 32:
                    raise ValueError()
            except (ValueError, TypeError) as exc:
                raise ValueError(f"Loon WireGuard {key} must encode 32 bytes") from exc
    networks = array(item.get("allowed-ips", []), "WireGuard allowed IPs")
    if not networks:
        raise ValueError("Loon WireGuard requires allowed IP networks")
    try:
        networks = [str(ipaddress.ip_network(net, strict=False)) for net in networks]
    except (ValueError, TypeError) as exc:
        raise ValueError("Loon WireGuard allowed IP is invalid") from exc
    peer = ["public-key=" + quote(item["public-key"]), "allowed-ips=" + quote(",".join(networks))]
    if item.get("pre-shared-key"):
        peer.append("preshared-key=" + quote(item["pre-shared-key"]))
    if "reserved" in item:
        reserved = array(item["reserved"], "WireGuard reserved", 3)
        if len(reserved) != 3:
            raise ValueError("Loon WireGuard reserved requires three bytes")
        peer.append("reserved=[" + ",".join(str(integer(b, "reserved byte", 0, 255)) for b in reserved) + "]")
    host = atom(item.get("server"), "WireGuard endpoint", spaces=False)
    port = integer(item.get("port"), "WireGuard endpoint port", 1, 65535)
    peer.append(f"endpoint={'[' + host + ']' if ':' in host and not host.startswith('[') else host}:{port}")
    return "{" + ",".join(peer) + "}"


def render_wireguard(item):
    name = atom(item["name"], "WireGuard name")
    if item.get("udp") is False:
        raise ValueError("Loon WireGuard cannot disable UDP")
    fields = ["wireguard"]
    for key, family, dest in (("ip", 4, "interface-ip"), ("ipv6", 6, "interface-ipV6")):
        if item.get(key):
            try:
                addr = ipaddress.ip_interface(item[key])
                if addr.version != family or addr.network.prefixlen != addr.max_prefixlen:
                    raise ValueError()
            except ValueError as exc:
                raise ValueError("Loon WireGuard requires host interface addresses") from exc
            fields.append(dest + "=" + str(addr.ip))
    if not (item.get("ip") or item.get("ipv6")):
        raise ValueError("Loon WireGuard requires an interface address")
    try:
        if len(base64.b64decode(item.get("private-key", ""), validate=True)) != 32:
            raise ValueError()
    except (ValueError, TypeError) as exc:
        raise ValueError("Loon WireGuard private-key must encode 32 bytes") from exc
    peer_keys = {"public-key", "pre-shared-key", "allowed-ips", "reserved"}
    if "peers" in item:
        if peer_keys.intersection(item):
            raise ValueError("Loon WireGuard cannot mix flat peer settings with peers")
        peers = array(item["peers"], "WireGuard peers", 16)
        if not peers:
            raise ValueError("Loon WireGuard requires at least one peer")
    else:
        peers = [{key: item[key] for key in peer_keys | {"server", "port"} if key in item}]
    rendered_peers = [render_wireguard_peer(peer) for peer in peers]
    fields.append("private-key=" + quote(item["private-key"]))
    for key, dest, low, high in (("mtu", "mtu", 576, 65535), ("persistent-keepalive", "keepalive", 0, 65535)):
        if key in item:
            raw = item[key]
            number = int(raw) if isinstance(raw, str) and raw.isdecimal() else raw
            fields.append(dest + "=" + str(integer(number, key, low, high)))
    dns_families = set()
    for dns in array(item.get("dns", []), "WireGuard DNS", 2):
        try:
            address = ipaddress.ip_address(dns)
        except ValueError as exc:
            raise ValueError("Loon WireGuard DNS must be an IP address") from exc
        if address.version in dns_families:
            raise ValueError("Loon WireGuard accepts one DNS per IP family")
        dns_families.add(address.version)
        fields.append(("dns" if address.version == 4 else "dnsv6") + "=" + str(address))
    if set(item) & {"fast-open", "tfo", "block-quic", "ip-mode", "server-dns"}:
        raise ValueError("Loon WireGuard common node options are not mapped yet")
    fields.append("peers=[" + ",".join(rendered_peers) + "]")
    fields.append("udp=true")
    return name + " = " + ",".join(fields)


def render_settings(settings):
    """Sections after [Rule]; General options are emitted by the producer."""
    lines = []
    if settings["hosts"]:
        lines.extend(["", "[Host]"])
        lines.extend(f"{item['match']} = {item['value']}" for item in settings["hosts"])
    for key, section in (("remote_rewrites", "Remote Rewrite"), ("remote_scripts", "Remote Script")):
        if settings[key]:
            lines.extend(["", f"[{section}]"])
            for item in settings[key]:
                parts = [item["url"]]
                if item["tag"]:
                    parts.append(f"tag={item['tag']}")
                if item.get("img_url"):
                    parts.append(f"img-url={item['img_url']}")
                # Official script/rewrite declarations use enable, not enabled.
                parts.append(f"enable={literal(item['enabled'])}")
                lines.append(", ".join(parts))
    if settings["scripts"]:
        lines.extend(["", "[Script]"])
        for item in settings["scripts"]:
            head = item["type"]
            if "pattern" in item:
                head += " " + item["pattern"]
            elif "schedule" in item:
                head += ' "' + item["schedule"] + '"'
            parts = [f"script-path={item['url']}", f"timeout={item['timeout']}", f"enable={literal(item['enabled'])}"]
            if item["tag"]:
                parts.append(f"tag={item['tag']}")
            for key in ("requires_body", "binary_body_mode"):
                if key in item:
                    parts.append(key.replace("_", "-") + "=" + literal(item[key]))
            if "argument" in item:
                parts.append('argument="' + item["argument"] + '"')
            lines.append(head + " " + ",".join(parts))
    if settings["mitm"]:
        item = settings["mitm"]
        lines.extend(["", "[Mitm]", "enable = " + literal(item["enabled"]),
                      "hostname = " + ",".join(item["hostname"]),
                      "skip-server-cert-verify = " + literal(item["skip_server_cert_verify"])])
        for key in ("ca_p12", "ca_passphrase"):
            if key in item:
                lines.append(key.replace("_", "-") + " = " + item[key])
    return lines
