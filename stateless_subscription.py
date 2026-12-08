"""Decode self-contained subscription links without server-side storage."""
import base64
import binascii
import json
import re

from source_fetch import validate_url

MAX_TOKEN_LENGTH = 6000
ALLOWED_OPTIONS = frozenset({
    "port", "dns", "group_mode", "service_mode", "icon_set", "dns_preset",
    "ipv6", "allow-lan", "services", "service_order", "regions", "include_ads",
    "include_geo", "include_c_trader", "include_mt5", "custom_rules", "rule_providers",
    "node_sort", "rule_order", "custom_icons",
})
ALLOWED_V2_OPTIONS = ALLOWED_OPTIONS | frozenset({
    "excluded_node_ids", "node_renames_by_id", "custom_node_groups",
    "endpoint_overrides", "proxy_chains", "service_node_groups",
})


class SubscriptionLinkError(ValueError):
    pass


def decode_link(token):
    if not isinstance(token, str) or not 1 <= len(token) <= MAX_TOKEN_LENGTH or not re.fullmatch(r"[A-Za-z0-9_-]+", token):
        raise SubscriptionLinkError("invalid link")
    try:
        raw = base64.b64decode(token + "=" * (-len(token) % 4), altchars=b"-_", validate=True)
        value = json.loads(raw.decode("utf-8"))
    except (binascii.Error, UnicodeError, json.JSONDecodeError):
        raise SubscriptionLinkError("invalid link") from None
    if not isinstance(value, dict) or type(value.get("version")) is not int or value["version"] not in (1, 2, 3):
        raise SubscriptionLinkError("invalid link")
    version = value["version"]
    if set(value) != ({"version", "urls", "preset", "options"} if version == 3 else {"version", "url", "preset", "options"}) or not isinstance(value["preset"], str) or not isinstance(value["options"], dict) or set(value["options"]) - (ALLOWED_OPTIONS if version == 1 else ALLOWED_V2_OPTIONS):
        raise SubscriptionLinkError("invalid link")
    urls = value["urls"] if version == 3 else [value["url"]]
    if not isinstance(urls, list) or (version == 3 and not 2 <= len(urls) <= 8):
        raise SubscriptionLinkError("invalid link")
    for url in urls:
        validate_url(url)
    if len(set(urls)) != len(urls):
        raise SubscriptionLinkError("duplicate sources")
    return value
