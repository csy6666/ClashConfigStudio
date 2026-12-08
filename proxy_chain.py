"""Validation and materialization helpers for profile-level proxy chains.

Chains bind nodes by stable fingerprints (legacy names remain accepted), with
an optional custom group as entry. Full-path strategies expand entry members
into independent end-to-end routes. Original nodes remain unchanged.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import urllib.parse
from typing import Iterable


MAX_PROXY_CHAINS = 16
MAX_CHAIN_HOPS = 8
MAX_CHAIN_NAME_LENGTH = 80
MAX_CHAIN_VARIANTS = 64
DEFAULT_TEST_URL = "https://www.gstatic.com/generate_204"


def node_reference_id(proxy: dict) -> str:
    value = {key: item for key, item in proxy.items() if key not in {"name", "_node_id"}}
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()[:24]


def _health_check(value: object) -> dict | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("proxy chain health_check must be an object")
    mode = value.get("mode", "off")
    if not isinstance(mode, str):
        raise ValueError("invalid proxy chain health check mode")
    if mode not in {"off", "url-test", "fallback", "load-balance"}:
        raise ValueError("invalid proxy chain health check mode")
    if mode == "off":
        return None
    url = value.get("url", DEFAULT_TEST_URL)
    if not isinstance(url, str) or len(url) > 2048 or any(ch.isspace() for ch in url):
        raise ValueError("invalid proxy chain health check URL")
    try:
        parsed = urllib.parse.urlsplit(url)
        port = parsed.port
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.fragment or port == 0:
            raise ValueError()
    except ValueError:
        raise ValueError("proxy chain health check URL must be HTTP(S) without credentials or fragment") from None
    interval, tolerance = value.get("interval", 300), value.get("tolerance", 50)
    if type(interval) is not int or not 30 <= interval <= 86400:
        raise ValueError("proxy chain health check interval must be 30-86400 seconds")
    if type(tolerance) is not int or not 0 <= tolerance <= 10000:
        raise ValueError("proxy chain health check tolerance must be 0-10000 ms")
    return {"mode": mode, "url": url, "interval": interval, "tolerance": tolerance}


def normalize_proxy_chains(value: object) -> list[dict]:
    """Return safe, deduplicated chain definitions."""
    if value is None or value == [] or value == {}:
        return []
    if not isinstance(value, list) or len(value) > MAX_PROXY_CHAINS:
        raise ValueError(f"proxy_chains must be a list of at most {MAX_PROXY_CHAINS} items")
    result: list[dict] = []
    names: set[str] = set()
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("proxy chain entries must be objects")
        name = str(item.get("name", "")).strip()
        if not name or len(name) > MAX_CHAIN_NAME_LENGTH or any(ch in name for ch in "\r\n"):
            raise ValueError("proxy chain name is required and must be at most 80 characters")
        if name.casefold() in names:
            raise ValueError("proxy chain names must be unique")
        raw_hops = item.get("hops", [])
        if not isinstance(raw_hops, list) or not 2 <= len(raw_hops) <= MAX_CHAIN_HOPS:
            raise ValueError(f"proxy chain hops must contain 2 to {MAX_CHAIN_HOPS} node names")
        if any(not isinstance(hop, str) for hop in raw_hops):
            raise ValueError("proxy chain hop names must be strings")
        hops = [hop.strip() for hop in raw_hops]
        if any(not hop or len(hop) > 256 or any(ch in hop for ch in "\r\n") for hop in hops):
            raise ValueError("proxy chain hop names are invalid")
        if len(set(hops)) != len(hops):
            raise ValueError("proxy chain hops must be unique")
        enabled = item.get("enabled", True)
        if type(enabled) is not bool:
            raise ValueError("proxy chain enabled must be a boolean")
        chain = {"name": name, "hops": hops, "enabled": enabled}
        if "udp" in item:
            if type(item["udp"]) is not bool:
                raise ValueError("proxy chain udp must be a boolean")
            chain["udp"] = item["udp"]
        refs = item.get("hop_refs")
        if refs is not None:
            if not isinstance(refs, list) or len(refs) != len(hops):
                raise ValueError("proxy chain hop_refs must match hops")
            clean_refs = []
            for index, ref in enumerate(refs):
                if ref is None:
                    clean_refs.append(None)
                elif isinstance(ref, dict) and set(ref) == {"group"} and index == 0 and ref["group"] == hops[0]:
                    clean_refs.append({"group": ref["group"]})
                elif isinstance(ref, dict) and set(ref) <= {"node_id", "variant_id"} and "node_id" in ref and all(isinstance(v, str) and re.fullmatch(r"[0-9a-f]{24}", v) for v in ref.values()):
                    clean_refs.append(dict(ref))
                else:
                    raise ValueError("invalid proxy chain hop reference")
            chain["hop_refs"] = clean_refs
        health = _health_check(item.get("health_check"))
        if health:
            chain["health_check"] = health
        result.append(chain)
        names.add(name.casefold())
    return result


def _chain_tag(name: str, existing: set[str]) -> str:
    tag = name
    if tag.casefold() in {name.casefold() for name in existing}:
        raise ValueError(f"proxy chain name conflicts with a node: {name}")
    return tag


def _internal_tag(chain_name: str, hop_index: str, existing: set[str]) -> str:
    # Keep the tag deterministic and outside normal user-facing names.
    base = f"__chain__{chain_name}__{hop_index}"
    tag = base
    suffix = 2
    while tag in existing:
        tag = f"{base}_{suffix}"
        suffix += 1
    return tag


def _validate_chain_dependencies(proxies: list[dict], entry_groups: dict[str, list[str]]) -> None:
    """Check both group membership and dialer edges without recursive traversal."""
    graph = {str(proxy["name"]): set() for proxy in proxies}
    graph.update({name: set(members) for name, members in entry_groups.items()})
    graph.update({group["name"]: set(group["members"]) for group in chain_strategy_groups(proxies)})
    for proxy in proxies:
        target = proxy.get("_chain_detour") or proxy.get("dialer-proxy") or proxy.get("detour")
        if target in graph:
            graph[str(proxy["name"])].add(target)
    parents = {name: set() for name in graph}
    for name, targets in graph.items():
        for target in targets:
            if target not in graph:
                raise ValueError(f"proxy chain entry group references missing node: {target}")
            parents[target].add(name)
    ready = [name for name, targets in graph.items() if not targets]
    visited = 0
    while ready:
        target = ready.pop()
        visited += 1
        for name in parents[target]:
            graph[name].remove(target)
            if not graph[name]:
                ready.append(name)
    if visited != len(graph):
        raise ValueError("proxy chain dependency cycle involving an entry group or node")


def resolve_chain_hops(chain: dict, proxies: list[dict], entry_groups: dict[str, list[str]]) -> list[str]:
    names = {str(proxy["name"]) for proxy in proxies}
    resolved = []
    for index, name in enumerate(chain["hops"]):
        ref = (chain.get("hop_refs") or [None] * len(chain["hops"]))[index]
        if ref and "node_id" in ref:
            matches = [p for p in proxies if (p.get("_node_id") or node_reference_id(p)) == ref["node_id"]]
            if ref.get("variant_id"):
                matches = [p for p in matches if node_reference_id(p) == ref["variant_id"]]
            if len(matches) != 1:
                raise ValueError(f"proxy chain {chain['name']} hop {index + 1} stable reference is missing or ambiguous: {name}")
            name = str(matches[0]["name"])
        elif ref and "group" in ref and ref["group"] not in entry_groups:
            raise ValueError(f"proxy chain {chain['name']} references missing entry group: {name}")
        if index and name in entry_groups:
            raise ValueError("custom node groups may only be used as the first proxy chain hop")
        if name not in names and not (index == 0 and name in entry_groups):
            raise ValueError(f"proxy chain {chain['name']} references missing node: {name}")
        resolved.append(name)
    if len(set(resolved)) != len(resolved):
        raise ValueError("proxy chain resolves to repeated nodes")
    return resolved


def chain_strategy_groups(proxies: list[dict]) -> list[dict]:
    return list({p["_chain_group"]["name"]: p["_chain_group"] for p in proxies if p.get("_chain_group")}.values())


def _validate_chain_transport(hops: list[str], proxies: list[dict], entry_groups: dict[str, list[str]]) -> None:
    by_name = {str(proxy["name"]): proxy for proxy in proxies}
    def tcp_only(proxy):
        kind = str(proxy.get("type", "")).lower()
        return kind in {"http", "socks4"} or proxy.get("udp") is False or (kind == "socks" and str(proxy.get("version", "5")) != "5")
    # These protocols need a UDP socket to establish their server transport.
    # Reject clearly impossible paths, without claiming all other combinations
    # are supported by every client version.
    for index, current in enumerate(hops[1:], 1):
        if str(by_name[current].get("type", "")).lower() not in {"hysteria2", "tuic", "wireguard"}:
            continue
        for previous in hops[:index]:
            upstreams = entry_groups.get(previous, [previous])
            if any(tcp_only(by_name[name]) for name in upstreams):
                raise ValueError(f"proxy chain UDP transport required by {current}; preceding hop {previous} contains a TCP-only node")


def apply_proxy_chains(
    proxies: Iterable[dict], raw_chains: object,
    entry_groups: dict[str, list[str]] | None = None, reserved_names: Iterable[str] = (),
) -> list[dict]:
    """Create selectable chain variants for normalized proxy objects.

    The input proxies must already have their final display names (including
    endpoint overrides and node overrides). Only the first hop may be a group.
    """
    chains = normalize_proxy_chains(raw_chains)
    base = [copy.deepcopy(proxy) for proxy in proxies]
    existing = {str(proxy.get("name", "")) for proxy in base}
    entry_groups = entry_groups or {}
    reserved_names = set(reserved_names)
    reserved = {str(name).casefold() for name in reserved_names}
    reserved.update(name.casefold() for name in entry_groups)
    generated: list[dict] = []
    occupied = existing | set(entry_groups) | reserved_names | {c["name"] for c in chains}
    for chain in chains:
        if not chain["enabled"]:
            continue
        hops = chain["hops"]
        if chain["name"].casefold() in reserved:
            raise ValueError(f"proxy chain name conflicts with an existing group: {chain['name']}")
        hops = resolve_chain_hops(chain, base, entry_groups)
        if hops[0] in entry_groups and not entry_groups[hops[0]]:
            raise ValueError(f"proxy chain {chain['name']} entry group has no matching nodes: {hops[0]}")
        if hops[0] in entry_groups and set(entry_groups[hops[0]]).intersection(hops[1:]):
            raise ValueError(f"proxy chain {chain['name']} entry group overlaps a later hop")
        _validate_chain_transport(hops, base, entry_groups)
        tag = _chain_tag(chain["name"], existing)
        health = chain.get("health_check")
        entries = entry_groups[hops[0]] if health and hops[0] in entry_groups else [hops[0]]
        if len(entries) > MAX_CHAIN_VARIANTS:
            raise ValueError(f"proxy chain health check supports at most {MAX_CHAIN_VARIANTS} entry members")
        finals = []
        members = []
        for variant, entry in enumerate(entries, 1):
            previous = entry
            entry_id = node_reference_id(next(p for p in base if p["name"] == entry)) if health else str(variant)
            for index, hop in enumerate(hops[1:], 1):
                source = next(proxy for proxy in base if proxy.get("name") == hop)
                clone = copy.deepcopy(source)
                internal = bool(health) or index != len(hops) - 1
                clone["name"] = _internal_tag(tag, f"{entry_id}_{index}", occupied) if internal else tag
                occupied.add(clone["name"])
                clone["_chain_generated"] = True
                clone["_chain_internal"] = internal
                clone["_chain_hops"] = [entry, *hops[1:index + 1]]
                clone["_chain_detour"] = previous
                generated.append(clone)
                previous = clone["name"]
            if health:
                finals.append(clone)
                members.append(clone["name"])
        if health:
            descriptor = {"name": tag, "members": members, "health_check": health, "hops": hops}
            for clone in finals:
                clone["_chain_group"] = descriptor
        existing.add(tag)
    if generated:
        _validate_chain_dependencies(base + generated, entry_groups)
    return base + generated


def chain_metadata(proxy: dict) -> dict | None:
    if not proxy.get("_chain_generated"):
        return None
    group = proxy.get("_chain_group")
    return {"name": group["name"] if group else str(proxy.get("name", "")), "hops": list(proxy.get("_chain_hops") or []), **({"health_check": group["health_check"]} if group else {})}
