#!/usr/bin/env python3
"""Build a full mihomo/Clash.Meta config from a node-only subscription.

The subscription URL is deliberately supplied at runtime so it is not saved
in this script or accidentally committed.  The generated YAML contains the
node credentials returned by the subscription and should be kept private.
"""

from __future__ import annotations

import argparse
import base64
import copy
import functools
import ipaddress
import json
import math
import re
import sys
import urllib.request
import urllib.parse
from pathlib import Path

import yaml
import safe_yaml
import loon_native

from proxy_chain import apply_proxy_chains, chain_metadata, chain_strategy_groups, node_reference_id, normalize_proxy_chains, resolve_chain_hops


GROUPS = [
    ("香港", r"(?i)(?:^|[-_ .])HK(?:[-_ .]|$)|香港|Hong[ -]?Kong"),
    ("台湾", r"(?i)(?:^|[-_ .])TW(?:[-_ .]|$)|台湾|Taiwan"),
    ("日本", r"(?i)(?:^|[-_ .])JP(?:[-_ .]|$)|日本|Japan"),
    ("美国", r"(?i)(?:^|[-_ .])US(?:A)?(?:[-_ .]|$)|美国|United[ -]?States"),
    ("加拿大", r"(?i)(?:^|[-_ .])CA(?:[-_ .]|$)|加拿大|Canada"),
    ("德国", r"(?i)(?:^|[-_ .])DE(?:[-_ .]|$)|德国|Germany|Deutschland"),
    ("新加坡", r"(?i)(?:^|[-_ .])SG(?:[-_ .]|$)|新加坡|Singapore"),
    ("韩国", r"(?i)(?:^|[-_ .])KR(?:[-_ .]|$)|韩国|南韩|South[ -]?Korea"),
    ("英国", r"(?i)(?:^|[-_ .])UK(?:[-_ .]|$)|英国|United[ -]?Kingdom|England"),
    ("法国", r"(?i)(?:^|[-_ .])FR(?:[-_ .]|$)|法国|France"),
    ("澳大利亚", r"(?i)(?:^|[-_ .])AU(?:[-_ .]|$)|澳大利亚|Australia"),
    ("荷兰", r"(?i)(?:^|[-_ .])NL(?:[-_ .]|$)|荷兰|Netherlands|Nederland"),
    ("印度", r"(?i)(?:^|[-_ .])IN(?:[-_ .]|$)|印度|India"),
    ("马来西亚", r"(?i)(?:^|[-_ .])MY(?:[-_ .]|$)|马来西亚|Malaysia"),
    ("泰国", r"(?i)(?:^|[-_ .])TH(?:[-_ .]|$)|泰国|Thailand"),
]
REGION_NAMES = [name for name, _ in GROUPS]
REGION_CANDIDATES = ["自动选择", "节点选择", *REGION_NAMES, "DIRECT"]

_REGION_FLAGS = {
    "香港": '<rect width="48" height="48" fill="#D9363E"/><circle cx="32" cy="32" r="3" fill="#FFF"/><circle cx="25" cy="24" r="3" fill="#FFF"/><circle cx="39" cy="24" r="3" fill="#FFF"/><circle cx="27" cy="39" r="3" fill="#FFF"/><circle cx="37" cy="39" r="3" fill="#FFF"/>',
    "台湾": '<rect width="48" height="48" fill="#D9363E"/><rect width="23" height="24" fill="#174A9C"/><circle cx="11.5" cy="12" r="6" fill="#FFF"/><circle cx="11.5" cy="12" r="3" fill="#174A9C"/>',
    "日本": '<rect width="48" height="48" fill="#FFF"/><circle cx="24" cy="24" r="10" fill="#C93645"/>',
    "美国": '<rect width="48" height="48" fill="#FFF"/><path d="M0 0h48v5H0zm0 10h48v5H0zm0 10h48v5H0zm0 10h48v5H0zm0 10h48v5H0z" fill="#C93B4B"/><path d="M0 0h23v25H0z" fill="#24467A"/><circle cx="6" cy="7" r="1.4" fill="#FFF"/><circle cx="16" cy="7" r="1.4" fill="#FFF"/><circle cx="11" cy="16" r="1.4" fill="#FFF"/>',
    "加拿大": '<rect width="48" height="48" fill="#FFF"/><path d="M0 0h11v48H0zm37 0h11v48H37z" fill="#D93945"/><path d="m24 10 3 8 6-3-3 7 6 2-8 4 2 10-6-5-6 5 2-10-8-4 6-2-3-7 6 3z" fill="#D93945"/>',
    "德国": '<path d="M0 0h48v16H0z" fill="#252525"/><path d="M0 16h48v16H0z" fill="#C73E48"/><path d="M0 32h48v16H0z" fill="#E9B94B"/>',
    "新加坡": '<path d="M0 0h48v24H0z" fill="#D83B48"/><path d="M0 24h48v24H0z" fill="#FFF"/><circle cx="18" cy="13" r="7" fill="#FFF"/><circle cx="21" cy="11" r="6" fill="#D83B48"/><circle cx="29" cy="7" r="1.5" fill="#FFF"/><circle cx="34" cy="12" r="1.5" fill="#FFF"/><circle cx="32" cy="19" r="1.5" fill="#FFF"/>',
    "韩国": '<rect width="48" height="48" fill="#FFF"/><path d="M24 13a11 11 0 0 1 0 22 5.5 5.5 0 0 0 0-11 5.5 5.5 0 0 1 0-11" fill="#D94850"/><path d="M24 35a11 11 0 0 1 0-22 5.5 5.5 0 0 0 0 11 5.5 5.5 0 0 1 0 11" fill="#28518A"/><path d="m8 10 10 4-2 4-10-4zm26 20 10 4-2 4-10-4zM35 9l9-4 2 4-9 4zM4 35l9-4 2 4-9 4z" fill="#222"/>',
    "英国": '<rect width="48" height="48" fill="#244478"/><path d="m0 0 48 48M48 0 0 48" stroke="#FFF" stroke-width="10"/><path d="m0 0 48 48M48 0 0 48" stroke="#D23D4A" stroke-width="4"/><path d="M20 0h8v48h-8zM0 20h48v8H0z" fill="#FFF"/><path d="M22 0h4v48h-4zM0 22h48v4H0z" fill="#D23D4A"/>',
    "法国": '<path d="M0 0h16v48H0z" fill="#244A88"/><path d="M16 0h16v48H16z" fill="#FFF"/><path d="M32 0h16v48H32z" fill="#D9414D"/>',
    "澳大利亚": '<rect width="48" height="48" fill="#244478"/><path d="M0 0h23v23H0z" fill="#244478"/><path d="m0 0 23 23m0-23L0 23" stroke="#FFF" stroke-width="5"/><path d="m0 0 23 23m0-23L0 23" stroke="#D6404D" stroke-width="2"/><path d="M9 0h5v23H9zM0 9h23v5H0z" fill="#FFF"/><path d="M10.5 0h2v23h-2zM0 10.5h23v2H0z" fill="#D6404D"/><circle cx="35" cy="12" r="2" fill="#FFF"/><circle cx="39" cy="29" r="2" fill="#FFF"/><circle cx="29" cy="37" r="2" fill="#FFF"/>',
    "荷兰": '<path d="M0 0h48v16H0z" fill="#D9414D"/><path d="M0 16h48v16H0z" fill="#FFF"/><path d="M0 32h48v16H0z" fill="#244A88"/>',
    "印度": '<path d="M0 0h48v16H0z" fill="#E99A42"/><path d="M0 16h48v16H0z" fill="#FFF"/><path d="M0 32h48v16H0z" fill="#3A8B5B"/><circle cx="24" cy="24" r="7" fill="none" stroke="#31558B" stroke-width="2"/><circle cx="24" cy="24" r="1.5" fill="#31558B"/><path d="M24 17v14m-7-7h14m-12-5 10 10m0-10L19 29" stroke="#31558B" stroke-width="1"/>',
    "马来西亚": '<path d="M0 0h48v6H0zm0 12h48v6H0zm0 24h48v6H0z" fill="#D9414D"/><path d="M0 0h24v24H0z" fill="#244478"/><circle cx="12" cy="12" r="7" fill="#F2C650"/><circle cx="15" cy="10" r="6" fill="#244478"/><path d="m19 5 1.4 3h3.2L21 10l1 3-2.4-1.8L17 13l1-3-2.6-2h3.2z" fill="#F2C650"/><path d="M0 18h48v6H0zm0 12h48v6H0zm0 12h48v6H0z" fill="#FFF"/>',
    "泰国": '<path d="M0 0h48v8H0z" fill="#D9414D"/><path d="M0 8h48v8H0z" fill="#FFF"/><path d="M0 16h48v16H0z" fill="#244478"/><path d="M0 32h48v8H0z" fill="#FFF"/><path d="M0 40h48v8H0z" fill="#D9414D"/>',
}

_GROUP_ICON_SYMBOLS = {
    "节点选择": ('#3977C3', '<circle cx="32" cy="32" r="19" fill="none" stroke="#FFF" stroke-width="4"/><path d="m39 23-5 13-13 5 5-13z" fill="#FFF"/><circle cx="32" cy="32" r="3" fill="#3977C3"/>'),
    "自动选择": ('#168D87', '<path d="M14 38a19 19 0 1 1 36 0" fill="none" stroke="#FFF" stroke-width="4" stroke-linecap="round"/><path d="m32 33 10-10" stroke="#FFF" stroke-width="4" stroke-linecap="round"/><circle cx="32" cy="33" r="4" fill="#FFF"/>'),
    "cTrader插件算法": ('#357A69', '<path d="M17 44V30h8v14m3 0V20h8v24m3 0V26h8v18" fill="none" stroke="#FFF" stroke-width="4" stroke-linejoin="round"/><path d="M16 20h8m-4-4v8" stroke="#FFF" stroke-width="3" stroke-linecap="round"/>'),
    "Pepperstone-MT5": ('#7A5C3A', '<path d="M16 18h32v28H16z" fill="none" stroke="#FFF" stroke-width="4"/><path d="M22 25h20M22 32h20M22 39h12" stroke="#FFF" stroke-width="4" stroke-linecap="round"/>'),
    "流媒体": ('#D64E61', '<path d="M24 18v28l23-14z" fill="#FFF"/>'),
    "Telegram": ('#298FC3', '<path d="m13 30 37-15-9 36-12-10-7 7 1-12z" fill="#FFF"/><path d="m23 36 18-15" stroke="#298FC3" stroke-width="2"/>'),
    "TikTok": ('#242B3A', '<path d="M34 15v24a9 9 0 1 1-8-9" fill="none" stroke="#FFF" stroke-width="5" stroke-linecap="round"/><path d="M34 15c1 8 6 12 13 13" fill="none" stroke="#79D7CF" stroke-width="5" stroke-linecap="round"/>'),
    "Facebook-社交": ('#476BB5', '<circle cx="24" cy="25" r="7" fill="#FFF"/><circle cx="41" cy="27" r="6" fill="#D8E5FF"/><path d="M12 47c1-9 5-13 12-13s11 4 12 13m0-10c9-2 15 2 16 10" fill="none" stroke="#FFF" stroke-width="4" stroke-linecap="round"/>'),
    "Google": ('#4385D1', '<circle cx="32" cy="32" r="17" fill="none" stroke="#FFF" stroke-width="6"/><path d="M33 32h17v6H33z" fill="#FFF"/><path d="M48 25a18 18 0 0 1 0 14" fill="none" stroke="#F3C24F" stroke-width="5"/>'),
    "Microsoft": ('#2575B9', '<path d="M15 15h14v14H15zm20 0h14v14H35zM15 35h14v14H15zm20 0h14v14H35z" fill="#FFF"/>'),
    "Apple": ('#353945', '<path d="M32 24c-5-7-15-4-16 7-1 9 6 20 11 19 3-1 5-2 8 0 5 2 12-9 12-17-1-8-8-12-15-9zm-1-4c1-7 6-11 12-11-1 7-5 11-12 11z" fill="#FFF"/>'),
    "开发者服务": ('#327D70', '<path d="m25 19-13 13 13 13m14-26 13 13-13 13m-3-31-8 36" fill="none" stroke="#FFF" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>'),
    "Discord": ('#5869B8', '<path d="M19 20c8-4 18-4 26 0 4 6 6 13 6 21-6 5-11 7-17 7l-3-4-3 4c-6 0-11-2-17-7 0-8 2-15 8-21z" fill="#FFF"/><circle cx="25" cy="34" r="3" fill="#5869B8"/><circle cx="39" cy="34" r="3" fill="#5869B8"/>'),
    "X-Twitter": ('#272A30', '<path d="M17 15h10l20 34H37zM47 15 18 49h10l29-34z" fill="#FFF"/>'),
    "AI服务": ('#7B68B2', '<path d="m32 12 4.5 14.5L51 32l-14.5 4.5L32 51l-4.5-14.5L13 32l14.5-5.5z" fill="#FFF"/><path d="m48 12 2 6 6 2-6 2-2 6-2-6-6-2 6-2z" fill="#D9D0FF"/>'),
    "游戏平台": ('#52709B', '<path d="M19 23h26c6 0 10 5 11 13l1 8c1 6-5 9-10 5l-7-6H24l-7 6c-5 4-11 1-10-5l1-8c1-8 5-13 11-13z" fill="#FFF"/><path d="M20 30v12m-6-6h12" stroke="#52709B" stroke-width="4" stroke-linecap="round"/><circle cx="43" cy="33" r="2.5" fill="#52709B"/><circle cx="49" cy="39" r="2.5" fill="#52709B"/>'),
}

_STREAMING_ICON_COLORS = {
    "Netflix": "#d81f26", "YouTube": "#e62140", "Disney+": "#176484",
    "Prime Video": "#1677c8", "HBO Max": "#57418c", "Hulu": "#16834e",
    "Spotify": "#15954a", "Crunchyroll": "#d97016", "巴哈姆特动画疯": "#268f97",
    "Abema": "#43434a", "BBC iPlayer": "#a6326a", "哔哩哔哩": "#00a1d6",
}
for _name, _color in _STREAMING_ICON_COLORS.items():
    _initial = "巴" if _name == "巴哈姆特动画疯" else _name[0]
    _GROUP_ICON_SYMBOLS[_name] = (_color, f'<text x="32" y="43" text-anchor="middle" font-family="sans-serif" font-size="34" font-weight="bold" fill="#FFF">{_initial}</text>')

_AI_ICON_COLORS = {
    "ChatGPT": "#168371", "OpenAI API": "#315e53", "Claude": "#b65f42",
    "Anthropic API": "#8a5c49", "Grok": "#303239", "Perplexity": "#187a83",
    "Poe": "#654bc4", "Gemini": "#596dcc",
}
for _name, _color in _AI_ICON_COLORS.items():
    _GROUP_ICON_SYMBOLS[_name] = (_color, f'<text x="32" y="43" text-anchor="middle" font-family="sans-serif" font-size="34" font-weight="bold" fill="#FFF">{_name[0]}</text>')

_FINANCE_ICON_COLORS = {
    "国内银行": "#236e98", "国内支付": "#198368", "国内证券": "#a54b49",
    "TradingView": "#306fbd", "Investing.com": "#8c7645", "Interactive Brokers": "#a94446",
    "OANDA": "#3e7181", "Binance": "#a98a13", "OKX": "#434950",
    "Bybit": "#a56d24", "Coinbase": "#3668c8", "Kraken": "#6454a1",
}
for _name, _color in _FINANCE_ICON_COLORS.items():
    _GROUP_ICON_SYMBOLS[_name] = (_color, f'<text x="32" y="43" text-anchor="middle" font-family="sans-serif" font-size="34" font-weight="bold" fill="#FFF">{_name[0]}</text>')


# Only link to upstream assets; no third-party artwork is bundled here.
ICON_SETS = {
    "configharbor": {"name": "ConfigHarbor 自制（内嵌）", "base_url": "", "source_url": ""},
    "qure-color": {"name": "Qure 彩色", "base_url": "https://raw.githubusercontent.com/Koolson/Qure/master/IconSet/Color/", "source_url": "https://github.com/Koolson/Qure"},
    "qure-dark": {"name": "Qure 深色", "base_url": "https://raw.githubusercontent.com/Koolson/Qure/master/IconSet/Dark/", "source_url": "https://github.com/Koolson/Qure"},
    "qure-mini": {"name": "Qure mini", "base_url": "https://raw.githubusercontent.com/Koolson/Qure/master/IconSet/mini/", "source_url": "https://github.com/Koolson/Qure"},
    "orz-mini": {"name": "Orz-3 mini", "base_url": "https://raw.githubusercontent.com/Orz-3/mini/master/Alpha/", "source_url": "https://github.com/Orz-3/mini"},
    "myclash": {"name": "MyClash PNG", "base_url": "https://raw.githubusercontent.com/AIsouler/MyClash/main/Icons/png/", "source_url": "https://github.com/AIsouler/MyClash"},
}
DNS_PRESETS = {
    "current": {"name": "当前配置", "description": "保留当前阿里 DNS 与 Cloudflare DNS 的分流方式。"},
    "myclash": {"name": "MyClash 式分流", "description": "国内域名使用直连 DNS，海外域名使用经所选代理访问的 Cloudflare / Google DoH。"},
    "proxy-all": {"name": "全域 DoH 经代理", "description": "普通域名查询统一经所选代理访问 Cloudflare / Google DoH；节点启动解析仍使用直连引导 DNS。"},
}
STASH_DNS_PRESETS = {
    "default": {"name": "沿用默认", "description": "保持现有 Stash DNS 配置。"},
    "split": {"name": "国内直连 / 海外代理（测试版）", "description": "国内 DNS 直连，海外 DNS 使用自动代理组；需要 Stash iOS/iPadOS 3.6+，须实测 DNS 出站。"},
}
EGERN_DNS_PRESETS = {
    "default": {"name": "沿用客户端默认", "description": "不覆盖 Egern 的 DNS 设置。"},
    "split": {"name": ".cn 直连 / 其他代理（测试版）", "description": ".cn 使用国内 DNS，其他域名使用代理 DoH；节点域名和启动解析仍可能直连，失败回退需实测。"},
}
_QURE_COMMON_ICONS = {
    "节点选择": "Proxy.png", "自动选择": "Auto.png",
    "香港": "HK.png", "台湾": "TW.png", "日本": "JP.png", "美国": "US.png",
    "加拿大": "CA.png", "德国": "DE.png", "新加坡": "SG.png", "韩国": "KR.png",
    "英国": "UK.png", "印度": "IN.png", "马来西亚": "MY.png", "泰国": "TH.png",
    "流媒体": "Streaming.png", "Telegram": "Telegram.png", "TikTok": "TikTok.png",
    "Facebook-社交": "Facebook.png", "Google": "Google.png", "Microsoft": "Microsoft.png",
    "Apple": "Apple.png", "X-Twitter": "Twitter.png", "游戏平台": "Game.png",
}
# Case and coverage differ between collections, including the three Qure sets.
_ICON_FILES = {
    "qure-color": {**_QURE_COMMON_ICONS, "法国": "FR.png", "澳大利亚": "AU.png", "开发者服务": "GitHub.png", "Discord": "Discord.png", "AI服务": "ChatGPT.png"},
    "qure-dark": {**_QURE_COMMON_ICONS},
    "qure-mini": {**_QURE_COMMON_ICONS},
    "orz-mini": {
        "节点选择": "proxy.png", "自动选择": "Urltest.png",
        "香港": "HK.png", "台湾": "TW.png", "日本": "JP.png", "美国": "US.png",
        "加拿大": "CA.png", "德国": "DE.png", "新加坡": "SG.png", "韩国": "KR.png",
        "英国": "UK.png", "法国": "FR.png", "澳大利亚": "AU.png", "荷兰": "NL.png",
        "印度": "IN.png", "泰国": "TH.png", "流媒体": "Streaming.png",
        "Telegram": "Telegram.png", "TikTok": "TikTok.png", "Google": "Google.png",
        "Microsoft": "Microsoft.png", "Apple": "Apple.png", "开发者服务": "github.png",
        "X-Twitter": "Twitter.png", "游戏平台": "steam.png",
    },
    "myclash": {
        "节点选择": "Proxy.png", "自动选择": "Auto.png", "香港": "HongKong.png",
        "台湾": "Taiwan.png", "日本": "Japan.png", "美国": "America.png", "新加坡": "Singapore.png",
        "流媒体": "Netflix.png", "Telegram": "Telegram.png", "TikTok": "TikTok.png",
        "Facebook-社交": "Meta.png", "Google": "Google.png", "Microsoft": "Microsoft.png",
        "Apple": "Apple.png", "开发者服务": "GitHub.png", "X-Twitter": "Twitter.png",
        "AI服务": "OpenAI.png", "游戏平台": "Steam.png",
    },
}


@functools.lru_cache(maxsize=256)
def _group_icon(name: str, icon_set: str = "configharbor") -> str:
    filename = _ICON_FILES.get(icon_set, {}).get(name)
    if filename:
        return ICON_SETS[icon_set]["base_url"] + urllib.parse.quote(filename)
    if name in _REGION_FLAGS:
        content = f'<g transform="translate(8 8)"><rect width="48" height="48" rx="8" fill="#FFF"/>{_REGION_FLAGS[name]}</g>'
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">{content}</svg>'
    else:
        color, symbol = _GROUP_ICON_SYMBOLS.get(name, ("#58718E", '<circle cx="32" cy="32" r="16" fill="none" stroke="#FFF" stroke-width="4"/><circle cx="32" cy="32" r="5" fill="#FFF"/>'))
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect x="2" y="2" width="60" height="60" rx="19" fill="{color}"/>{symbol}</svg>'
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")

# Explicit domain lists keep these rules independent of a particular geodata
# release. They are intentionally small, common service domains; Final handles
# everything else through a selectable proxy-or-direct fallback.
SERVICES = [
    ("国内银行", ["icbc.com.cn", "abchina.com", "boc.cn", "ccb.com", "bankcomm.com", "cmbchina.com", "cmbc.com.cn", "spdb.com.cn", "cib.com.cn", "psbc.com", "cebbank.com", "cgbchina.com.cn", "hxb.com.cn", "bank.ecitic.com", "bank.pingan.com", "bankofbeijing.com.cn", "bankofshanghai.com", "nbcb.com.cn", "njcb.com.cn", "czbank.com"], REGION_CANDIDATES),
    ("国内支付", ["alipay.com", "alipayobjects.com", "tenpay.com", "unionpay.com", "95516.com"], REGION_CANDIDATES),
    ("国内证券", ["citics.com", "htsec.com", "gtja.com", "eastmoney.com", "10jqka.com.cn", "xueqiu.com"], REGION_CANDIDATES),
    ("TradingView", ["tradingview.com"], REGION_CANDIDATES),
    ("Cloudflare", ["cloudflare.com", "cloudflare-dns.com", "one.one.one.one"], REGION_CANDIDATES),
    ("Investing.com", ["investing.com"], REGION_CANDIDATES),
    ("Interactive Brokers", ["interactivebrokers.com", "ibkr.com"], REGION_CANDIDATES),
    ("OANDA", ["oanda.com"], REGION_CANDIDATES),
    ("Binance", ["binance.com"], REGION_CANDIDATES),
    ("OKX", ["okx.com"], REGION_CANDIDATES),
    ("Bybit", ["bybit.com"], REGION_CANDIDATES),
    ("Coinbase", ["coinbase.com"], REGION_CANDIDATES),
    ("Kraken", ["kraken.com"], REGION_CANDIDATES),
    ("OpenAI API", ["api.openai.com"], REGION_CANDIDATES),
    ("Anthropic API", ["api.anthropic.com"], REGION_CANDIDATES),
    ("ChatGPT", ["chatgpt.com", "chat.openai.com", "oaistatic.com", "oaiusercontent.com"], REGION_CANDIDATES),
    ("Claude", ["claude.ai", "claude.com"], REGION_CANDIDATES),
    ("Grok", ["grok.com", "x.ai"], REGION_CANDIDATES),
    ("Perplexity", ["perplexity.ai"], REGION_CANDIDATES),
    ("Poe", ["poe.com"], REGION_CANDIDATES),
    ("Gemini", ["gemini.google.com", "generativelanguage.googleapis.com"], REGION_CANDIDATES),
    ("Netflix", ["netflix.com", "netflix.net", "nflxvideo.net", "nflximg.net", "nflxext.com", "nflxso.net", "nflximg.com"], REGION_CANDIDATES),
    ("YouTube", ["youtube.com", "youtu.be", "googlevideo.com", "ytimg.com", "youtube-nocookie.com", "youtubei.googleapis.com"], REGION_CANDIDATES),
    ("Disney+", ["disneyplus.com", "disney-plus.net", "dssott.com", "bamgrid.com"], REGION_CANDIDATES),
    ("Prime Video", ["primevideo.com", "amazonvideo.com", "aiv-cdn.net", "aiv-delivery.net"], REGION_CANDIDATES),
    ("HBO Max", ["max.com", "hbomax.com", "hbo.com", "hbomaxcdn.com"], REGION_CANDIDATES),
    ("Hulu", ["hulu.com", "huluim.com", "hulustream.com"], REGION_CANDIDATES),
    ("Spotify", ["spotify.com", "spotifycdn.com", "spotifycdn.net", "scdn.co"], REGION_CANDIDATES),
    ("Crunchyroll", ["crunchyroll.com", "crunchyrollcdn.com"], REGION_CANDIDATES),
    ("巴哈姆特动画疯", ["anime.gamer.com.tw", "gamer-cds.cdn.hinet.net"], REGION_CANDIDATES),
    ("Abema", ["abema.tv", "abema.io", "abemavod.akamaized.net"], REGION_CANDIDATES),
    ("BBC iPlayer", ["bbc.co.uk", "bbc.com", "bbci.co.uk"], REGION_CANDIDATES),
    ("哔哩哔哩", ["bilibili.com", "bilibili.tv", "bilivideo.com", "bilivideo.cn", "b23.tv"], REGION_CANDIDATES),
    (
        "流媒体",
        [
            "netflix.com", "netflix.net", "nflxvideo.net", "nflximg.net",
            "nflxext.com", "disneyplus.com", "disney-plus.net", "hulu.com", "huluim.com",
            "primevideo.com", "amazonvideo.com", "max.com", "hbomax.com",
            "paramountplus.com", "peacocktv.com", "crunchyroll.com",
            "youtube.com", "youtu.be", "googlevideo.com", "ytimg.com", "youtube-nocookie.com",
            "twitch.tv", "twitchcdn.net", "spotify.com", "spotifycdn.com", "soundcloud.com",
        ],
        ["自动选择", "美国", "日本", "新加坡", "香港", "台湾", "DIRECT"],
    ),
    (
        "Telegram",
        ["telegram.org", "t.me", "telegram.me", "telegram.dog", "telegra.ph", "tdesktop.com"],
        ["自动选择", "美国", "日本", "新加坡", "香港", "台湾", "DIRECT"],
    ),
    (
        "TikTok",
        [
            "tiktok.com", "tiktokv.com", "tiktokcdn.com", "tiktokcdn-us.com", "tiktok.com.cn",
            "byteoversea.com", "ibytedtos.com", "muscdn.com", "musical.ly", "byteoversea.net",
        ],
        ["自动选择", "美国", "日本", "新加坡", "台湾", "香港", "DIRECT"],
    ),
    (
        "Facebook-社交",
        [
            "facebook.com", "facebook.net", "fbcdn.net", "fbsbx.com", "facebookmail.com",
            "messenger.com", "instagram.com", "threads.net", "whatsapp.com",
            "whatsapp.net", "oculus.com",
        ],
        ["自动选择", "美国", "日本", "新加坡", "香港", "台湾", "DIRECT"],
    ),
    (
        "Google",
        ["google.com", "googleapis.com", "gstatic.com", "googleusercontent.com", "google.co.jp"],
        ["自动选择", "美国", "日本", "新加坡", "香港", "台湾", "DIRECT"],
    ),
    (
        "Microsoft",
        ["microsoft.com", "live.com", "office.com", "windows.com", "xbox.com", "bing.com", "outlook.com", "onedrive.com", "sharepoint.com", "office.net"],
        ["自动选择", "美国", "日本", "新加坡", "香港", "台湾", "DIRECT"],
    ),
    (
        "Apple",
        ["apple.com", "icloud.com", "mzstatic.com", "apple-cloudkit.com", "appstore.com", "cdn-apple.com"],
        ["自动选择", "美国", "日本", "新加坡", "香港", "台湾", "DIRECT"],
    ),
    (
        "开发者服务",
        ["github.com", "githubusercontent.com", "githubassets.com", "gitlab.com", "npmjs.com", "pypi.org", "pythonhosted.org", "docker.com", "docker.io", "stackoverflow.com", "stackoverflowcdn.com", "jetbrains.com", "sourcegraph.com"],
        ["自动选择", "美国", "日本", "新加坡", "香港", "台湾", "DIRECT"],
    ),
    (
        "Discord",
        ["discord.com", "discordapp.com", "discordapp.net", "discordcdn.com", "discord.gg"],
        ["自动选择", "美国", "日本", "新加坡", "香港", "台湾", "DIRECT"],
    ),
    (
        "X-Twitter",
        ["x.com", "twitter.com", "t.co", "twimg.com", "ads-twitter.com"],
        ["自动选择", "美国", "日本", "新加坡", "香港", "台湾", "DIRECT"],
    ),
    (
        "AI服务",
        ["openai.com", "chatgpt.com", "oaistatic.com", "oaiusercontent.com", "anthropic.com", "claude.ai", "perplexity.ai", "huggingface.co", "cohere.com", "mistral.ai", "cursor.com", "windsurf.com"],
        ["自动选择", "美国", "日本", "新加坡", "香港", "台湾", "DIRECT"],
    ),
    (
        "游戏平台",
        ["steampowered.com", "steamcommunity.com", "steamstatic.com", "epicgames.com", "ea.com", "riotgames.com", "playstation.com", "xboxlive.com"],
        ["自动选择", "美国", "日本", "新加坡", "香港", "台湾", "DIRECT"],
    ),
]
SERVICE_NAMES = [name for name, _, _ in SERVICES]
STREAMING_SERVICE_NAMES = [
    "Netflix", "YouTube", "Disney+", "Prime Video", "HBO Max", "Hulu",
    "Spotify", "TikTok", "Crunchyroll", "巴哈姆特动画疯", "Abema", "BBC iPlayer", "哔哩哔哩",
]
AI_SERVICE_NAMES = ["ChatGPT", "OpenAI API", "Claude", "Anthropic API", "Grok", "Perplexity", "Poe", "Gemini"]
DOMESTIC_FINANCE_SERVICE_NAMES = ["国内银行", "国内支付", "国内证券"]
FINANCE_SERVICE_NAMES = ["TradingView", "Investing.com", "Interactive Brokers", "OANDA", "Binance", "OKX", "Bybit", "Coinbase", "Kraken", *DOMESTIC_FINANCE_SERVICE_NAMES]
FINAL_GROUP = "Final"
PEPPERSTONE_MT5_GROUP = "Pepperstone-MT5"
RESERVED_GROUP_NAMES = {"节点选择", "自动选择", FINAL_GROUP, "cTrader插件算法", PEPPERSTONE_MT5_GROUP, "DIRECT", "REJECT", "direct", "block", *REGION_NAMES, *SERVICE_NAMES}
RULE_PRESETS = {
    "full": {"services": SERVICE_NAMES, "regions": REGION_NAMES, "include_c_trader": True, "include_mt5": True, "include_geo": True, "include_ads": True},
    "minimal": {"services": [], "regions": REGION_NAMES, "include_c_trader": False, "include_mt5": False, "include_geo": True, "include_ads": True},
    "services": {"services": [*STREAMING_SERVICE_NAMES, "流媒体", "Telegram", *AI_SERVICE_NAMES, "AI服务", "开发者服务"], "regions": REGION_NAMES, "include_c_trader": False, "include_mt5": False, "include_geo": True, "include_ads": True},
    "streaming": {"services": [*STREAMING_SERVICE_NAMES, "流媒体"], "regions": REGION_NAMES, "include_c_trader": False, "include_mt5": False, "include_geo": True, "include_ads": True},
    "social": {"services": ["Telegram", "TikTok", "Facebook-社交", "Discord", "X-Twitter"], "regions": REGION_NAMES, "include_c_trader": False, "include_mt5": False, "include_geo": True, "include_ads": True},
    "ai_dev": {"services": [*AI_SERVICE_NAMES, "AI服务", "开发者服务"], "regions": REGION_NAMES, "include_c_trader": False, "include_mt5": False, "include_geo": True, "include_ads": True},
    "finance": {"services": FINANCE_SERVICE_NAMES, "regions": REGION_NAMES, "include_c_trader": True, "include_mt5": True, "include_geo": True, "include_ads": True},
    "gaming": {"services": ["游戏平台"], "regions": REGION_NAMES, "include_c_trader": False, "include_mt5": False, "include_geo": True, "include_ads": True},
    "asia": {"services": SERVICE_NAMES, "regions": ["香港", "台湾", "日本", "新加坡", "韩国", "马来西亚", "泰国"], "include_c_trader": False, "include_mt5": False, "include_geo": True, "include_ads": True},
    "loon": {"services": SERVICE_NAMES, "regions": REGION_NAMES, "include_c_trader": False, "include_mt5": False, "include_geo": False, "include_ads": False},
}

# The built-in Quantumult X profile mirrors the reference lazy configuration
# while keeping every resource editable through the profile/template JSON fields.
QUANTUMULT_X_DEFAULT_FILTERS = [
    {"url": "https://github.com/fmz200/wool_scripts/raw/main/QuantumultX/filter/filter.list", "tag": "广告拦截合集@奶思", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/ad(7).png"},
    {"url": "https://github.com/fmz200/wool_scripts/raw/main/QuantumultX/filter/blockAppleUpdate.list", "tag": "苹果屏蔽系统更新@奶思", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/Apple_01.png", "enabled": False},
    {"url": "https://github.com/fmz200/wool_scripts/raw/main/QuantumultX/filter/filterFix.list", "tag": "分流修正@奶思", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/warp.png"},
    {"url": "https://github.com/fmz200/wool_scripts/raw/main/Loon/rule/AI.list", "tag": "AI分流合集@奶思", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/ChatGPT3.png", "force_policy": "AI服务"},
    {"url": "https://github.com/fmz200/wool_scripts/raw/main/Loon/rule/Douyin.list", "tag": "抖音IP@奶思", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/Tiktok_09.png", "force_policy": "direct"},
    {"url": "https://github.com/fmz200/wool_scripts/raw/main/Loon/rule/RedBook.list", "tag": "小红书IP@奶思", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/xiaohongshu_01.png", "force_policy": "direct"},
    {"url": "https://github.com/fmz200/wool_scripts/raw/main/Loon/rule/KuaiShou.list", "tag": "快手IP@奶思", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/kuaishou_01.png", "force_policy": "direct"},
    {"url": "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/QuantumultX/TikTok/TikTok.list", "tag": "TikTok@bm7", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/Tiktok_09.png", "force_policy": "TikTok"},
    {"url": "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/QuantumultX/Telegram/Telegram.list", "tag": "Telegram@bm7", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/Telegram_01.png", "force_policy": "Telegram"},
    {"url": "https://github.com/fmz200/wool_scripts/raw/main/Loon/rule/AppleAll.list", "tag": "苹果服务@奶思", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/Apple_01.png", "force_policy": "Apple"},
    {"url": "https://github.com/fmz200/wool_scripts/raw/main/Loon/rule/Twitter.list", "tag": "Twitter@奶思", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/Twitter_01.png", "force_policy": "X-Twitter"},
    {"url": "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/QuantumultX/Google/Google.list", "tag": "Google@bm7", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/Google.png", "force_policy": "Google"},
    {"url": "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/QuantumultX/Spotify/Spotify.list", "tag": "Spotify@bm7", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/Spotify_01.png", "force_policy": "流媒体"},
    {"url": "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/rule/QuantumultX/GitHub/GitHub.list", "tag": "Github@bm7", "img_url": "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/icon/mini/github.png", "force_policy": "开发者服务"},
    {"url": "https://github.com/fmz200/wool_scripts/raw/main/QuantumultX/filter/talkatone.list", "tag": "Talkatone@奶思", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/Googlevoice_03.png", "force_policy": "美国"},
    {"url": "https://github.com/fmz200/wool_scripts/raw/main/Loon/rule/GeoIP_CN.list", "tag": "GeoIP_CN@奶思", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/CN_01.png", "force_policy": "direct"},
]
QUANTUMULT_X_DEFAULT_SETTINGS = {
    "server_check_url": "http://www.google.com/generate_204",
    "server_check_timeout": 3000,
    "profile_img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/author/fmz200-01.png",
    "dns_exclusion_list": ["*.cmpassport.com", "*.jegotrip.com.cn", "*.icitymobile.mobi", "id6.me", "*.pingan.com.cn", "*.cmbchina.com"],
    "geo_location_checker": ["http://ip-api.com/json/?lang=zh-CN", "https://raw.githubusercontent.com/fmz200/wool_scripts/main/QuantumultX/scripts/server_location.js"],
    "resource_parser_url": "https://raw.githubusercontent.com/KOP-XIAO/QuantumultX/master/Scripts/resource-parser.js",
    "excluded_routes": ["239.255.255.250/32"],
    "fallback_udp_policy": "direct",
    "udp_drop_list": ["443"],
    "dns": {
        "no_ipv6": True,
        "servers": ["223.5.5.5", "119.29.29.29"],
        "server_rules": [
            "/*itunes.apple.com/system", "/dl.google.com/119.29.29.29", "/dl.l.google.com/119.29.29.29",
            "/update.googleapis.com/119.29.29.29", "/*.dl.playstation.net/119.29.29.29",
            "/amplifi.lan/system", "/router.synology.com/system", "/sila.razer.com/system",
            "/router.asus.com/system", "/routerlogin.net/system", "/orbilogin.net/system",
            "/www.LinksysSmartWiFi.com/system", "/LinksysSmartWiFi.com/system", "/myrouter.local/system",
            "/www.miwifi.com/system", "/miwifi.com/system", "/mediarouter.home/system",
            "/tplogin.cn/system", "/tplinklogin.net/system", "/melogin.cn/system", "/falogin.cn/system",
            "/liquidlink.cn/119.29.29.29",
        ],
    },
    "rewrite_remote": [
        {"url": "https://github.com/fmz200/wool_scripts/raw/main/QuantumultX/rewrite/weibo.snippet", "tag": "微博去广告@奶思", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/Weibo-43.png"},
        {"url": "https://github.com/fmz200/wool_scripts/raw/main/QuantumultX/rewrite/rewrite.snippet", "tag": "广告拦截合集@奶思", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/ad(7).png", "update_interval": 604800},
        {"url": "https://github.com/fmz200/wool_scripts/raw/main/QuantumultX/rewrite/cookies.snippet", "tag": "获取cookie合集@奶思", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/Twoandz9/Flyingbird.png", "enabled": False, "update_interval": 604800},
        {"url": "https://raw.githubusercontent.com/app2smile/rules/master/module/spotify.conf", "tag": "Spotify音乐VIP@app2smile", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/Spotify_01.png"},
        {"url": "https://github.com/chavyleung/scripts/raw/master/box/rewrite/boxjs.rewrite.quanx.conf", "tag": "BoxJs", "img_url": "https://raw.githubusercontent.com/blackmatrix7/ios_rule_script/master/icon/mini/box.png"},
        {"url": "https://github.com/sub-store-org/Sub-Store/raw/master/config/QX.snippet", "tag": "Sub-Store", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/SubStore-01.png"},
        {"url": "https://raw.githubusercontent.com/Script-Hub-Org/Script-Hub/main/modules/script-hub.beta.qx.conf", "tag": "Script-Hub", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/Script-Hub.png"},
    ],
    "tasks": [
        {"schedule": "0 0/6 * * *", "url": "https://raw.githubusercontent.com/dompling/Script/master/gist/backup.js", "tag": "Gist备份", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/BoxJS.png", "enabled": False},
        {"schedule": "5 10 * * *", "url": "https://raw.githubusercontent.com/dompling/Script/master/gist/restore.js", "tag": "Gist恢复", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/BoxJS.png", "enabled": False},
        {"schedule": "event-interaction", "url": "https://raw.githubusercontent.com/KOP-XIAO/QuantumultX/master/Scripts/streaming-ui-check.js", "tag": "流媒体-解锁查询", "img_url": "checkmark.seal.system"},
        {"schedule": "event-interaction", "url": "https://raw.githubusercontent.com/I-am-R-E/Functional-Store-Hub/Master/NodeLinkCheck/Script/NodeLinkCheck.js", "tag": "Env代理链路检测", "img_url": "https://raw.githubusercontent.com/Koolson/Qure/master/IconSet/Color/Stack.png"},
        {"schedule": "event-interaction", "url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/QuantumultX/scripts/server_info.js", "tag": "节点详情查询", "img_url": "https://raw.githubusercontent.com/fmz200/wool_scripts/main/icons/apps/ipInfo.png"},
        {"schedule": "event-interaction", "url": "https://raw.githubusercontent.com/KOP-XIAO/QuantumultX/master/Scripts/traffic-check.js", "tag": "策略流量查询", "img_url": "arrow.up.arrow.down.circle.system"},
        {"schedule": "event-interaction", "url": "https://raw.githubusercontent.com/getsomecat/Qx/main/Net_Speed.js", "tag": "节点速度测试", "img_url": "bolt.square.fill.system"},
        {"schedule": "event-interaction", "url": "https://raw.githubusercontent.com/KOP-XIAO/QuantumultX/master/Scripts/server-info-plus.js", "tag": "节点信息查询", "img_url": "tag.circle.system"},
    ],
    "mitm": {"hostname": ["-www.google.com"], "skip_validating_cert": True},
}


def node_fingerprint(proxy: dict) -> str:
    return node_reference_id(proxy)


def _normalize_custom_node_groups(value: object) -> list[dict]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 32:
        raise ValueError("custom node groups must be a list of at most 32 items")
    groups = []
    names = set()
    reserved_names = {reserved.casefold() for reserved in RESERVED_GROUP_NAMES}
    total_nodes = 0
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("custom node group entries must be objects")
        name = str(item.get("name", "")).strip()
        if not name or len(name) > 64 or any(ord(char) < 32 or char in "," for char in name):
            raise ValueError("custom node group name is invalid")
        normalized_name = name.casefold()
        if normalized_name in names or normalized_name in reserved_names:
            raise ValueError("custom node group name is duplicate or reserved")
        raw_ids = item.get("node_ids", [])
        if not isinstance(raw_ids, list) or not raw_ids or len(raw_ids) > 3000:
            raise ValueError("custom node group must select 1 to 3000 nodes")
        mode = str(item.get("mode", "select")).strip().lower()
        if mode not in {"select", "url-test", "load-balance", "fallback"}:
            raise ValueError("custom node group mode must be select, url-test, load-balance, or fallback")
        node_ids = list(dict.fromkeys(str(node_id).strip().lower() for node_id in raw_ids))
        if any(not re.fullmatch(r"[0-9a-f]{24}", node_id) for node_id in node_ids):
            raise ValueError("custom node group node_ids are invalid")
        total_nodes += len(node_ids)
        if total_nodes > 3000:
            raise ValueError("custom node groups exceed the 3000 selected node limit")
        names.add(normalized_name)
        groups.append({"name": name, "node_ids": node_ids, "mode": mode})
    return groups


def _normalize_service_node_groups(value: object, services: list[str], custom_groups: list[dict]) -> dict[str, list[str]]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("service node groups must be an object")
    names = {group["name"].casefold(): group["name"] for group in custom_groups}
    result = {}
    for raw_service, raw_groups in value.items():
        service = str(raw_service).strip()
        if service not in SERVICE_NAMES or service not in services:
            raise ValueError("service node group contains an unknown service")
        if not isinstance(raw_groups, list) or len(raw_groups) > 32:
            raise ValueError("service node group entries must be a list of at most 32 items")
        selected = []
        for raw_group in raw_groups:
            group_name = str(raw_group).strip()
            canonical = names.get(group_name.casefold())
            if canonical is None:
                raise ValueError("service node group references an unknown custom node group")
            if canonical not in selected:
                selected.append(canonical)
        if selected:
            result[service] = selected
    return result


def _normalize_egern_rule_sets(value: object) -> list[dict]:
    if not isinstance(value, list) or len(value) > 32:
        raise ValueError("Egern rule sets must be an array of at most 32 items")
    result = []
    for entry in value:
        if not isinstance(entry, dict) or set(entry) - {"url", "outbound", "update_interval"}:
            raise ValueError("Egern rule set has unsupported fields")
        url, outbound = entry.get("url"), entry.get("outbound")
        if not isinstance(url, str) or len(url) > 2048 or any(c.isspace() or ord(c) < 32 for c in url):
            raise ValueError("Egern rule set URL is invalid")
        try:
            parsed = urllib.parse.urlsplit(url)
            port = parsed.port
        except ValueError as exc:
            raise ValueError("Egern rule set URL is invalid") from exc
        if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.fragment or port == 0:
            raise ValueError("Egern rule set URL must be HTTPS without credentials or a fragment")
        if not isinstance(outbound, str) or not outbound.strip() or len(outbound) > 128:
            raise ValueError("Egern rule set outbound is invalid")
        interval = entry.get("update_interval", 86400)
        if isinstance(interval, bool) or not isinstance(interval, int) or not 60 <= interval <= 2592000:
            raise ValueError("Egern rule set update interval must be between 60 and 2592000 seconds")
        result.append({"url": url, "outbound": outbound.strip(), "update_interval": interval})
    return result


def _normalize_egern_modules(value: object) -> list[dict]:
    if not isinstance(value, list) or len(value) > 64:
        raise ValueError("Egern modules must be an array of at most 64 items")
    result = []
    urls = set()
    for entry in value:
        supported_fields = {"name", "url", "enabled", "update_interval", "compat_arguments", "env", "icon", "open_url"}
        if not isinstance(entry, dict) or set(entry) - supported_fields:
            raise ValueError("Egern module has unsupported fields")
        name, url = entry.get("name", ""), entry.get("url")
        if not isinstance(name, str) or len(name) > 128 or any(ord(char) < 32 for char in name):
            raise ValueError("Egern module name is invalid")
        if not isinstance(url, str) or len(url) > 2048 or any(char.isspace() or ord(char) < 32 for char in url):
            raise ValueError("Egern module URL is invalid")
        try:
            parsed = urllib.parse.urlsplit(url)
            port = parsed.port
        except ValueError as exc:
            raise ValueError("Egern module URL is invalid") from exc
        if parsed.scheme:
            if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.fragment or port == 0:
                raise ValueError("Egern module URL must be a local path or HTTP(S) URL without credentials or a fragment")
        elif parsed.netloc or url.startswith("//"):
            raise ValueError("Egern module local path is invalid")
        if url in urls:
            raise ValueError("Egern module URLs must be unique")
        enabled = entry.get("enabled", True)
        if type(enabled) is not bool:
            raise ValueError("Egern module enabled must be a boolean")
        urls.add(url)
        item = {"url": url, "enabled": enabled}
        if name.strip():
            item["name"] = name.strip()
        if "update_interval" in entry:
            interval = entry["update_interval"]
            if isinstance(interval, bool) or not isinstance(interval, int) or not 1 <= interval <= 2147483647:
                raise ValueError("Egern module update interval must be a positive 32-bit integer")
            item["update_interval"] = interval
        if "compat_arguments" in entry:
            arguments = entry["compat_arguments"]
            if not isinstance(arguments, dict) or len(arguments) > 64 or any(
                not isinstance(key, str) or not key or len(key) > 128 or
                not isinstance(argument, (str, int, float, bool)) or
                isinstance(argument, float) and not math.isfinite(argument) or
                isinstance(argument, str) and (len(argument) > 1024 or any(ord(char) < 32 for char in argument)) or
                any(ord(char) < 32 for char in key)
                for key, argument in arguments.items()
            ):
                raise ValueError("Egern module compatibility arguments must contain scalar values")
            item["compat_arguments"] = copy.deepcopy(arguments)
        if "env" in entry:
            env = entry["env"]
            if not isinstance(env, dict) or len(env) > 64 or any(
                not isinstance(key, str) or not key or len(key) > 128 or
                not isinstance(value, str) or len(value) > 2048 or
                any(ord(char) < 32 for char in key + value)
                for key, value in env.items()
            ):
                raise ValueError("Egern module env must be a string map")
            item["env"] = copy.deepcopy(env)
        for field in ("icon", "open_url"):
            if field in entry:
                field_value = entry[field]
                if not isinstance(field_value, str) or not field_value or len(field_value) > 2048 or any(ord(char) < 32 for char in field_value):
                    raise ValueError(f"Egern module {field} is invalid")
                item[field] = field_value
        result.append(item)
    return result


def _normalize_egern_url_rewrites(value: object) -> list[dict]:
    if not isinstance(value, list) or len(value) > 64:
        raise ValueError("Egern URL rewrites must be an array of at most 64 items")
    result = []
    for entry in value:
        if not isinstance(entry, dict) or set(entry) - {"match", "location", "status_code", "disabled"}:
            raise ValueError("Egern URL rewrite has unsupported fields")
        match = entry.get("match")
        location = entry.get("location")
        if not isinstance(match, str) or not match or len(match) > 4096 or any(ord(char) < 32 for char in match):
            raise ValueError("Egern URL rewrite match is invalid")
        if not isinstance(location, str) or not location or len(location) > 4096 or any(ord(char) < 32 for char in location):
            raise ValueError("Egern URL rewrite location is invalid")
        item = {"match": match, "location": location}
        if "status_code" in entry:
            status_code = entry["status_code"]
            if isinstance(status_code, bool) or status_code not in {301, 302, 307, 308}:
                raise ValueError("Egern URL rewrite status_code must be 301, 302, 307, or 308")
            item["status_code"] = status_code
        if "disabled" in entry:
            disabled = entry["disabled"]
            if type(disabled) is not bool:
                raise ValueError("Egern URL rewrite disabled must be a boolean")
            item["disabled"] = disabled
        result.append(item)
    return result


def _normalize_egern_rules(value: object) -> list[dict]:
    allowed_types = {
        "domain", "domain_suffix", "domain_keyword", "domain_regex", "domain_wildcard",
        "geoip", "ip_cidr", "ip_cidr6", "asn", "url_regex", "user_agent", "dest_port",
        "protocol", "ssid", "bssid", "cellular",
    }
    if not isinstance(value, list) or len(value) > 128:
        raise ValueError("Egern rules must be an array of at most 128 items")
    result = []
    for entry in value:
        if not isinstance(entry, dict) or set(entry) - {"type", "match", "policy", "name", "no_resolve", "disabled"}:
            raise ValueError("Egern rule has unsupported fields")
        kind = str(entry.get("type", "")).strip().lower()
        match = entry.get("match")
        policy = str(entry.get("policy", "")).strip()
        if kind not in allowed_types:
            raise ValueError("Egern rule type is invalid")
        if not isinstance(match, str) or not match or len(match) > 4096 or any(ord(char) < 32 for char in match):
            raise ValueError("Egern rule match is invalid")
        if not policy or len(policy) > 128:
            raise ValueError("Egern rule policy is invalid")
        if kind in {"domain_regex", "url_regex"}:
            try:
                re.compile(match)
            except re.error as exc:
                raise ValueError(f"Egern {kind} match is invalid") from exc
        elif kind == "geoip":
            if not re.fullmatch(r"[A-Za-z]{2}", match):
                raise ValueError("Egern geoip requires a two-letter country code")
            match = match.upper()
        elif kind in {"ip_cidr", "ip_cidr6"}:
            try:
                network = ipaddress.ip_network(match, strict=False)
            except ValueError as exc:
                raise ValueError(f"Egern {kind} match is invalid") from exc
            if (kind == "ip_cidr" and network.version != 4) or (kind == "ip_cidr6" and network.version != 6):
                raise ValueError(f"Egern {kind} address family is invalid")
            match = str(network)
        elif kind == "dest_port":
            _validate_egern_port_hopping(match, "dest_port")
        elif kind == "protocol":
            if match.lower() not in {"tcp", "udp", "http", "https", "quic", "stun"}:
                raise ValueError("Egern protocol match is invalid")
            match = match.lower()
        elif kind in {"domain", "domain_suffix", "domain_keyword"} and (
            any(char.isspace() for char in match) or "/" in match or ":" in match
        ):
            raise ValueError(f"Egern {kind} match is invalid")
        item = {"type": kind, "match": match, "policy": policy}
        if "name" in entry:
            name = entry["name"]
            if not isinstance(name, str) or len(name) > 128 or any(ord(char) < 32 for char in name):
                raise ValueError("Egern rule name is invalid")
            item["name"] = name
        if "no_resolve" in entry:
            no_resolve = entry["no_resolve"]
            if type(no_resolve) is not bool:
                raise ValueError("Egern rule no_resolve must be a boolean")
            if kind not in {"geoip", "ip_cidr", "ip_cidr6", "asn"}:
                raise ValueError(f"Egern {kind} cannot use no_resolve")
            item["no_resolve"] = no_resolve
        if "disabled" in entry:
            disabled = entry["disabled"]
            if type(disabled) is not bool:
                raise ValueError("Egern rule disabled must be a boolean")
            item["disabled"] = disabled
        result.append(item)
    return result


def _normalize_egern_policy_groups(value: object) -> list[dict]:
    group_types = {"select", "auto_test", "smart", "fallback", "load_balance", "external", "conditional"}
    if not isinstance(value, list) or len(value) > 64:
        raise ValueError("Egern policy_groups must be a list of at most 64 entries")
    result = []
    for wrapper in value:
        if not isinstance(wrapper, dict) or len(wrapper) != 1 or next(iter(wrapper)) not in group_types:
            raise ValueError("Egern policy group type is invalid")
        kind, raw = next(iter(wrapper.items()))
        if not isinstance(raw, dict) or not isinstance(raw.get("name"), str) or not raw["name"].strip():
            raise ValueError(f"Egern {kind} policy group requires a name")
        name = raw["name"].strip()
        if len(name) > 128 or any(ord(char) < 32 for char in name):
            raise ValueError(f"Egern {kind} policy group name is invalid")
        common = {"name", "icon", "hidden", "block_quic", "prev_hop", "latency_test_url"}
        common |= {
            "type", "urls", "policies", "flatten", "filter", "interval", "tolerance", "timeout",
            "update_interval", "priorities", "algorithm", "rules", "default_policy",
        }
        if set(raw) - common:
            raise ValueError(f"Egern {kind} policy group has unsupported fields")
        group = copy.deepcopy(raw)
        group["name"] = name
        for field in ("hidden", "block_quic", "flatten"):
            if field in group and type(group[field]) is not bool:
                raise ValueError(f"Egern {kind} policy group {field} must be a boolean")
        for field in ("icon", "prev_hop", "latency_test_url", "filter", "default_policy"):
            if field in group and (not isinstance(group[field], str) or not group[field]):
                raise ValueError(f"Egern {kind} policy group {field} is invalid")
        if "policies" in group and (
            not isinstance(group["policies"], list) or any(not isinstance(item, str) or not item for item in group["policies"])
        ):
            raise ValueError(f"Egern {kind} policy group policies must be a list of strings")
        if kind in {"select", "auto_test", "smart", "fallback", "load_balance"} and not group.get("policies"):
            raise ValueError(f"Egern {kind} policy group requires policies")
        if "filter" in group:
            try:
                re.compile(group["filter"])
            except re.error as exc:
                raise ValueError(f"Egern {kind} policy group filter is invalid") from exc
        if "priorities" in group:
            priorities = group["priorities"]
            if not isinstance(priorities, dict) or any(
                not isinstance(pattern, str) or not isinstance(weight, (int, float)) or
                isinstance(weight, bool) or not math.isfinite(weight) or weight < 0
                for pattern, weight in priorities.items()
            ):
                raise ValueError(f"Egern {kind} policy group priorities are invalid")
            for pattern in priorities:
                try:
                    re.compile(pattern)
                except re.error as exc:
                    raise ValueError(f"Egern {kind} policy group priority regex is invalid") from exc
        for field in ("interval", "timeout", "tolerance", "update_interval"):
            if field in group and (isinstance(group[field], bool) or not isinstance(group[field], int)):
                raise ValueError(f"Egern {kind} policy group {field} must be an integer")
        if "interval" in group and not -2147483648 <= group["interval"] <= 2147483647:
            raise ValueError(f"Egern {kind} policy group interval is out of range")
        if "timeout" in group and not 1 <= group["timeout"] <= 60:
            raise ValueError(f"Egern {kind} policy group timeout must be between 1 and 60 seconds")
        if "tolerance" in group and group["tolerance"] < 0:
            raise ValueError(f"Egern {kind} policy group tolerance cannot be negative")
        if "update_interval" in group and group["update_interval"] > 2147483647:
            raise ValueError(f"Egern {kind} policy group update_interval is too large")
        if kind == "external":
            if group.get("type") not in {"select", "auto_test", "smart", "fallback", "load_balance"}:
                raise ValueError("Egern external policy group type is invalid")
            urls = group.get("urls")
            if not isinstance(urls, list) or not urls or len(urls) > 32 or any(
                not isinstance(url, str) or not url or len(url) > 2048 or any(char.isspace() or ord(char) < 32 for char in url)
                for url in urls
            ):
                raise ValueError("Egern external policy group requires a list of URLs or local paths")
            if any(url.startswith("//") or urllib.parse.urlsplit(url).scheme and urllib.parse.urlsplit(url).scheme not in {"http", "https"} for url in urls):
                raise ValueError("Egern external policy group URLs must be HTTP(S) or local paths")
        if kind == "conditional":
            rules = group.get("rules")
            if not isinstance(rules, list) or not rules:
                raise ValueError("Egern conditional policy group requires rules")
            for rule in rules:
                if not isinstance(rule, dict) or len(rule) != 1 or next(iter(rule)) not in {"ssid", "bssid", "cellular"}:
                    raise ValueError("Egern conditional rule type is invalid")
                condition = next(iter(rule.values()))
                if not isinstance(condition, dict) or set(condition) != {"match", "policy"} or any(
                    not isinstance(condition[field], str) or not condition[field] for field in ("match", "policy")
                ):
                    raise ValueError("Egern conditional rule requires match and policy")
            if not isinstance(group.get("default_policy"), str) or not group["default_policy"]:
                raise ValueError("Egern conditional policy group requires default_policy")
        if kind == "load_balance" and group.get("algorithm", "hash") not in {"hash", "round_robin"}:
            raise ValueError("Egern load_balance algorithm is invalid")
        result.append({kind: group})
    return result


def _normalize_egern_settings(value: object) -> dict:
    if not isinstance(value, dict) or len(value) > 40:
        raise ValueError("Egern settings must be an object with at most 40 fields")
    supported = {
        "auto_update", "ipv6", "http_port", "socks_port", "allow_external_connections", "vif_only",
        "block_quic", "close_connections_on_policy_change", "bypass_tunnel_proxy", "real_ip_domains",
        "hide_vpn_icon", "hijack_dns", "geoip_db_url", "asn_db_url", "proxy_latency_test_url",
        "direct_latency_test_url", "compat_route", "include_all_networks", "include_apns",
        "include_cellular_services", "include_local_networks", "vif_included_routes",
        "vif_excluded_routes", "header_rewrites", "body_rewrites", "scriptings", "map_locals",
        "mitm", "http_captures", "widgets", "default_subscription_group", "default_proxy_group", "dns",
    }
    if set(value) - supported:
        raise ValueError("Egern settings contain unsupported fields")
    result = copy.deepcopy(value)
    for field in (
        "ipv6", "allow_external_connections", "vif_only", "block_quic",
        "close_connections_on_policy_change", "hide_vpn_icon", "compat_route",
        "include_all_networks", "include_apns", "include_cellular_services", "include_local_networks",
    ):
        if field in result and type(result[field]) is not bool:
            raise ValueError(f"Egern {field} must be a boolean")
    if any(result.get(field) for field in ("include_apns", "include_cellular_services", "include_local_networks")) and not result.get("include_all_networks", False):
        raise ValueError("Egern include_apns, include_cellular_services, and include_local_networks require include_all_networks")
    for field in ("http_port", "socks_port"):
        if field in result and (type(result[field]) is not int or not 1 <= result[field] <= 65535):
            raise ValueError(f"Egern {field} must be between 1 and 65535")
    for field in (
        "bypass_tunnel_proxy", "real_ip_domains", "hijack_dns", "vif_included_routes",
        "vif_excluded_routes", "http_captures",
    ):
        if field in result and (
            not isinstance(result[field], list) or len(result[field]) > 256 or
            any(not isinstance(item, str) or not item or len(item) > 2048 or any(ord(char) < 32 for char in item) for item in result[field])
        ):
            raise ValueError(f"Egern {field} must be a list of strings")
    for field in (
        "geoip_db_url", "asn_db_url", "proxy_latency_test_url", "direct_latency_test_url",
        "default_subscription_group", "default_proxy_group",
    ):
        if field in result and (
            result[field] is not None and (
                not isinstance(result[field], str) or len(result[field]) > 2048 or any(ord(char) < 32 for char in result[field])
            )
        ):
            raise ValueError(f"Egern {field} is invalid")
    if "auto_update" in result:
        auto_update = result["auto_update"]
        if not isinstance(auto_update, dict) or set(auto_update) - {"url", "interval"}:
            raise ValueError("Egern auto_update has unsupported fields")
        if not isinstance(auto_update.get("url"), str) or not re.match(r"^https?://[^/\s]+", auto_update["url"]):
            raise ValueError("Egern auto_update requires a URL")
        if "interval" in auto_update and (
            type(auto_update["interval"]) is not int or not 1 <= auto_update["interval"] <= 2147483647
        ):
            raise ValueError("Egern auto_update interval must be a positive 32-bit integer")
    if "mitm" in result:
        mitm = result["mitm"]
        if not isinstance(mitm, dict) or set(mitm) - {"ca_p12", "ca_passphrase", "hostnames"}:
            raise ValueError("Egern mitm has unsupported fields")
        for field in ("ca_p12", "ca_passphrase"):
            if field in mitm and (not isinstance(mitm[field], str) or len(mitm[field]) > 2048):
                raise ValueError(f"Egern mitm {field} is invalid")
        if "hostnames" in mitm:
            hostnames = mitm["hostnames"]
            if not isinstance(hostnames, dict) or set(hostnames) - {"includes", "excludes"}:
                raise ValueError("Egern mitm hostnames has unsupported fields")
            for field in ("includes", "excludes"):
                entries = hostnames.get(field, [])
                if not isinstance(entries, list) or len(entries) > 256 or any(
                    not isinstance(item, str) or not item or len(item) > 512 for item in entries
                ):
                    raise ValueError(f"Egern mitm hostnames {field} must be a list of strings")
    if "header_rewrites" in result:
        rewrites = result["header_rewrites"]
        if not isinstance(rewrites, list) or len(rewrites) > 128:
            raise ValueError("Egern header_rewrites must be a list of at most 128 entries")
        for entry in rewrites:
            if not isinstance(entry, dict) or len(entry) != 1 or next(iter(entry)) not in {"add", "replace", "delete"}:
                raise ValueError("Egern header rewrite must contain one add, replace, or delete action")
            action = entry[next(iter(entry))]
            if not isinstance(action, dict) or set(action) - {"match", "name", "value", "type"}:
                raise ValueError("Egern header rewrite has unsupported fields")
            if not all(isinstance(action.get(field), str) and action[field] for field in ("match", "name", "type")):
                raise ValueError("Egern header rewrite requires match, name, and type")
            if action["type"] not in {"request", "response"}:
                raise ValueError("Egern header rewrite type must be request or response")
            if next(iter(entry)) != "delete" and not isinstance(action.get("value"), str):
                raise ValueError("Egern add or replace header rewrite requires a string value")
    if "body_rewrites" in result:
        rewrites = result["body_rewrites"]
        if not isinstance(rewrites, list) or len(rewrites) > 128:
            raise ValueError("Egern body_rewrites must be a list of at most 128 entries")
        for entry in rewrites:
            if not isinstance(entry, dict) or len(entry) != 1 or next(iter(entry)) not in {"response_regex", "request_jq"}:
                raise ValueError("Egern body rewrite must be response_regex or request_jq")
            kind, action = next(iter(entry.items()))
            required = {"match", "find", "replace"} if kind == "response_regex" else {"match", "filter"}
            if not isinstance(action, dict) or set(action) != required or any(
                not isinstance(action[field], str) or not action[field] for field in required
            ):
                raise ValueError(f"Egern {kind} body rewrite fields are invalid")
    if "scriptings" in result:
        scriptings = result["scriptings"]
        scripting_fields = {
            "http_request": {"name", "match", "script_url", "update_interval", "max_size", "timeout", "body_required"},
            "http_response": {"name", "match", "script_url", "update_interval", "max_size", "timeout", "body_required"},
            "schedule": {"name", "cron", "script_url", "update_interval", "timeout"},
            "generic": {"name", "script_url", "env"},
            "network": {"name", "script_url"},
        }
        if not isinstance(scriptings, list) or len(scriptings) > 128:
            raise ValueError("Egern scriptings must be a list of at most 128 entries")
        for entry in scriptings:
            if not isinstance(entry, dict) or len(entry) != 1 or next(iter(entry)) not in scripting_fields:
                raise ValueError("Egern scripting type is invalid")
            kind, script = next(iter(entry.items()))
            if not isinstance(script, dict) or set(script) - scripting_fields[kind]:
                raise ValueError(f"Egern {kind} scripting has unsupported fields")
            if any(not isinstance(script.get(field), str) or not script[field] for field in ("name", "script_url")):
                raise ValueError(f"Egern {kind} scripting requires name and script_url")
            if kind in {"http_request", "http_response"} and (
                not isinstance(script.get("match"), str) or not script["match"]
            ):
                raise ValueError(f"Egern {kind} scripting requires a match")
            if kind == "schedule" and (not isinstance(script.get("cron"), str) or not script["cron"]):
                raise ValueError("Egern schedule scripting requires a cron expression")
            for field in ("update_interval", "max_size", "timeout"):
                if field in script and (type(script[field]) is not int or script[field] <= 0):
                    raise ValueError(f"Egern scripting {field} must be a positive integer")
            if "body_required" in script and type(script["body_required"]) is not bool:
                raise ValueError("Egern scripting body_required must be a boolean")
            if "env" in script:
                env = script["env"]
                if not isinstance(env, dict) or any(
                    not isinstance(key, str) or not isinstance(value, str)
                    for key, value in env.items()
                ):
                    raise ValueError("Egern scripting env must be a string map")
    if "map_locals" in result:
        map_locals = result["map_locals"]
        if not isinstance(map_locals, list) or len(map_locals) > 128:
            raise ValueError("Egern map_locals must be a list of at most 128 entries")
        for entry in map_locals:
            if not isinstance(entry, dict) or set(entry) - {"match", "status_code", "headers", "body"}:
                raise ValueError("Egern Map Local has unsupported fields")
            if not isinstance(entry.get("match"), str) or not entry["match"]:
                raise ValueError("Egern Map Local requires a match")
            if "status_code" in entry and (
                type(entry["status_code"]) is not int or not 100 <= entry["status_code"] <= 599
            ):
                raise ValueError("Egern Map Local status_code is invalid")
            if "headers" in entry and (
                not isinstance(entry["headers"], dict) or any(
                    not isinstance(key, str) or not isinstance(value, str)
                    for key, value in entry["headers"].items()
                )
            ):
                raise ValueError("Egern Map Local headers must be a string map")
            if "body" in entry and not isinstance(entry["body"], str):
                raise ValueError("Egern Map Local body must be a string")
    if "widgets" in result:
        widgets = result["widgets"]
        if not isinstance(widgets, list) or len(widgets) > 64:
            raise ValueError("Egern widgets must be a list of at most 64 entries")
        for widget in widgets:
            if not isinstance(widget, dict) or set(widget) - {"name", "env"} or not isinstance(widget.get("name"), str) or not widget["name"]:
                raise ValueError("Egern widget fields are invalid")
            env = widget.get("env", {})
            if not isinstance(env, dict) or any(
                not isinstance(key, str) or not isinstance(value, str)
                for key, value in env.items()
            ):
                raise ValueError("Egern widget env must be a string map")
    if "dns" in result:
        dns = result["dns"]
        dns_fields = {"bootstrap", "upstreams", "forward", "hosts", "block_ips", "public_ip_lookup_url", "proxy_nameservers", "skip_tls_verify"}
        if not isinstance(dns, dict) or set(dns) - dns_fields:
            raise ValueError("Egern custom DNS has unsupported fields")
        if "skip_tls_verify" in dns and type(dns["skip_tls_verify"]) is not bool:
            raise ValueError("Egern custom DNS skip_tls_verify must be a boolean")
        for field in ("bootstrap", "block_ips", "proxy_nameservers"):
            if field in dns and (
                not isinstance(dns[field], list) or any(not isinstance(item, str) or not item for item in dns[field])
            ):
                raise ValueError(f"Egern custom DNS {field} must be a list of strings")
        if "upstreams" in dns and (
            not isinstance(dns["upstreams"], dict) or any(
                not isinstance(name, str) or not isinstance(servers, list) or
                any(not isinstance(server, str) or not server for server in servers)
                for name, servers in dns["upstreams"].items()
            )
        ):
            raise ValueError("Egern custom DNS upstreams must map names to server lists")
        if "forward" in dns:
            forward = dns["forward"]
            forward_types = {"domain", "keyword", "suffix", "wildcard", "regex", "proxy_rule_set", "ssid", "bssid", "cellular"}
            if not isinstance(forward, list) or len(forward) > 128:
                raise ValueError("Egern custom DNS forward must be a list of forwarding rules")
            for entry in forward:
                if not isinstance(entry, dict) or len(entry) != 1:
                    raise ValueError("Egern custom DNS forward rule must have one condition")
                kind, condition = next(iter(entry.items()))
                if kind not in forward_types or not isinstance(condition, dict):
                    raise ValueError("Egern custom DNS forward condition is invalid")
                if set(condition) - {"match", "value", "disabled", "update_interval"}:
                    raise ValueError("Egern custom DNS forward rule has unsupported fields")
                if not isinstance(condition.get("match"), str) or not condition["match"]:
                    raise ValueError("Egern custom DNS forward rule requires a match")
                if not isinstance(condition.get("value"), str) or not condition["value"]:
                    raise ValueError("Egern custom DNS forward rule requires a value")
                if "disabled" in condition and type(condition["disabled"]) is not bool:
                    raise ValueError("Egern custom DNS forward disabled must be a boolean")
                if "update_interval" in condition and (
                    type(condition["update_interval"]) is not int or condition["update_interval"] <= 0
                ):
                    raise ValueError("Egern custom DNS forward update_interval must be positive")
        if "hosts" in dns and (
            not isinstance(dns["hosts"], dict) or any(
                not isinstance(domain, str) or not domain or
                not isinstance(addresses, (str, list)) or
                isinstance(addresses, str) and not addresses or
                isinstance(addresses, list) and any(not isinstance(address, str) or not address for address in addresses)
                for domain, addresses in dns["hosts"].items()
            )
        ):
            raise ValueError("Egern custom DNS hosts must map names to address lists")
        for field in ("public_ip_lookup_url",):
            if field in dns and not isinstance(dns[field], str):
                raise ValueError(f"Egern custom DNS {field} must be a string")
    return result


def _normalize_loon_rule_sets(value: object) -> list[dict]:
    if not isinstance(value, list) or len(value) > 32:
        raise ValueError("Loon remote rules must be an array of at most 32 items")
    result = []
    for entry in value:
        if not isinstance(entry, dict) or set(entry) - {"url", "outbound", "tag", "enabled"}:
            raise ValueError("Loon remote rule has unsupported fields")
        url = entry.get("url")
        if not isinstance(url, str) or len(url) > 2048 or any(c.isspace() or ord(c) < 32 or c in ',"' for c in url):
            raise ValueError("Loon remote rule URL is invalid")
        try:
            parsed = urllib.parse.urlsplit(url)
            port = parsed.port
        except ValueError as exc:
            raise ValueError("Loon remote rule URL is invalid") from exc
        if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.fragment or port == 0:
            raise ValueError("Loon remote rule URL must be HTTPS without credentials or a fragment")
        outbound = entry.get("outbound")
        tag = entry.get("tag", "")
        if not isinstance(outbound, str) or not outbound.strip() or len(outbound) > 128 or any(c in outbound for c in ',=\r\n"'):
            raise ValueError("Loon remote rule outbound is invalid")
        if not isinstance(tag, str) or len(tag) > 128 or any(c in tag for c in ',=\r\n"'):
            raise ValueError("Loon remote rule tag is invalid")
        enabled = entry.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ValueError("Loon remote rule enabled must be a boolean")
        result.append({"url": url, "outbound": outbound.strip(), "tag": tag.strip(), "enabled": enabled})
    return result


def _normalize_quantumult_x_filters(value: object) -> list[dict]:
    if not isinstance(value, list) or len(value) > 32:
        raise ValueError("Quantumult X remote filters must be an array of at most 32 items")
    result = []
    tags = set()
    for entry in value:
        if not isinstance(entry, dict) or set(entry) - {"url", "tag", "img_url", "force_policy", "update_interval", "enabled", "opt_parser"}:
            raise ValueError("Quantumult X remote filter has unsupported fields")
        tag = entry.get("tag")
        outbound = entry.get("force_policy", "")
        if not isinstance(tag, str) or not tag.strip() or tag != tag.strip() or len(tag) > 128 or any(ord(c) < 32 or c in ',="' for c in tag):
            raise ValueError("Quantumult X remote filter tag is invalid")
        if tag in tags:
            raise ValueError("Quantumult X remote filter tags must be unique")
        img_url = entry.get("img_url", "")
        if img_url and not (isinstance(img_url, str) and (img_url.endswith(".system") or img_url.startswith("https://"))):
            raise ValueError("Quantumult X remote filter img_url must be HTTPS or a system icon")
        if not isinstance(outbound, str) or len(outbound) > 128 or outbound != outbound.strip() or any(ord(c) < 32 or c in ',="' for c in outbound):
            raise ValueError("Quantumult X remote filter force_policy is invalid")
        parsed = _normalize_loon_rule_sets([{"url": entry.get("url"), "tag": tag, "outbound": outbound or "DIRECT", "enabled": entry.get("enabled", True)}])[0]
        interval = entry.get("update_interval", 86400)
        if isinstance(interval, bool) or not isinstance(interval, int) or not 60 <= interval <= 2592000:
            raise ValueError("Quantumult X filter update_interval must be between 60 and 2592000 seconds")
        tags.add(tag)
        result.append({"url": parsed["url"], "tag": tag, "img_url": img_url, "force_policy": outbound, "update_interval": interval, "enabled": parsed["enabled"], "opt_parser": bool(entry.get("opt_parser", False))})
    return result


def _qx_text(value: object, label: str, *, max_length: int = 2048, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or len(value) > max_length or any(ord(char) < 32 for char in value):
        raise ValueError(f"Quantumult X {label} is invalid")
    if not allow_empty and not value.strip():
        raise ValueError(f"Quantumult X {label} is required")
    return value


def _qx_url(value: object, label: str, *, https_only: bool = False) -> str:
    text = _qx_text(value, label)
    try:
        parsed = urllib.parse.urlsplit(text)
        port = parsed.port
    except ValueError as exc:
        raise ValueError(f"Quantumult X {label} is invalid") from exc
    if parsed.scheme not in ({"https"} if https_only else {"http", "https"}) or not parsed.hostname or parsed.username or parsed.password or parsed.fragment or port == 0:
        raise ValueError(f"Quantumult X {label} must be a public URL")
    return text


def _qx_resource_entries(value: object, label: str, *, allow_force_policy: bool = False) -> list[dict]:
    if not isinstance(value, list) or len(value) > 32:
        raise ValueError(f"Quantumult X {label} must be an array of at most 32 items")
    result = []
    seen = set()
    for entry in value:
        allowed = {"url", "tag", "img_url", "update_interval", "enabled", "opt_parser"}
        if allow_force_policy:
            allowed.add("force_policy")
        if not isinstance(entry, dict) or set(entry) - allowed:
            raise ValueError(f"Quantumult X {label} entry has unsupported fields")
        url = _qx_url(entry.get("url"), f"{label} URL", https_only=True)
        tag = _qx_text(entry.get("tag", ""), f"{label} tag", max_length=128, allow_empty=True)
        if any(char in tag for char in ',="'):
            raise ValueError(f"Quantumult X {label} tag contains a delimiter")
        img_url = entry.get("img_url", "")
        if img_url and not (isinstance(img_url, str) and (img_url.endswith(".system") or img_url.startswith("https://"))):
            raise ValueError(f"Quantumult X {label} img_url must be HTTPS or a system icon")
        if tag and tag in seen:
            raise ValueError(f"Quantumult X {label} tags must be unique")
        interval = entry.get("update_interval", 86400)
        if isinstance(interval, bool) or not isinstance(interval, int) or not 60 <= interval <= 2592000:
            raise ValueError(f"Quantumult X {label} update_interval must be between 60 and 2592000 seconds")
        enabled = entry.get("enabled", True)
        if type(enabled) is not bool:
            raise ValueError(f"Quantumult X {label} enabled must be a boolean")
        opt_parser = entry.get("opt_parser", False)
        if type(opt_parser) is not bool:
            raise ValueError(f"Quantumult X {label} opt_parser must be a boolean")
        item = {"url": url, "tag": tag, "img_url": img_url, "update_interval": interval, "enabled": enabled, "opt_parser": opt_parser}
        if allow_force_policy:
            force_policy = entry.get("force_policy", "")
            if not isinstance(force_policy, str) or len(force_policy) > 128 or any(ord(char) < 32 or char in ',="' for char in force_policy):
                raise ValueError(f"Quantumult X {label} force_policy is invalid")
            item["force_policy"] = force_policy.strip()
        result.append(item)
        if tag:
            seen.add(tag)
    return result


def _normalize_quantumult_x_settings(value: object) -> dict:
    if value in (None, {}):
        value = {}
    if not isinstance(value, dict):
        raise ValueError("Quantumult X settings must be an object")
    allowed = {
        "server_check_url", "server_check_timeout", "profile_img_url", "dns_exclusion_list",
        "geo_location_checker", "resource_parser_url", "excluded_routes", "fallback_udp_policy",
        "udp_whitelist", "udp_drop_list", "dns", "server_remote", "rewrite_local", "rewrite_remote",
        "tasks", "http_backend", "mitm", "chain_domains", "chain_services",
    }
    if set(value) - allowed:
        raise ValueError("Quantumult X settings has unsupported fields")
    result = {
        "server_check_url": _qx_url(value.get("server_check_url", "https://www.gstatic.com/generate_204"), "server_check_url"),
        "server_check_timeout": value.get("server_check_timeout", 3000),
        "profile_img_url": "",
        "dns_exclusion_list": [],
        "geo_location_checker": [],
        "resource_parser_url": "",
        "excluded_routes": [],
        "fallback_udp_policy": value.get("fallback_udp_policy", "direct"),
        "udp_whitelist": [],
        "udp_drop_list": [],
        "dns": {"no_system": False, "no_ipv6": False, "servers": [], "server_rules": []},
        "server_remote": [],
        "rewrite_local": [],
        "rewrite_remote": [],
        "tasks": [],
        "http_backend": [],
        "mitm": {"hostname": [], "skip_validating_cert": False, "passphrase": "", "p12": ""},
    }
    services = value.get("chain_services", [])
    if not isinstance(services, list) or len(services) > len(SERVICE_NAMES) or any(not isinstance(service, str) or service not in SERVICE_NAMES for service in services):
        raise ValueError("Quantumult X chain_services contains an unknown service")
    result["chain_services"] = list(dict.fromkeys(services))
    domains = value.get("chain_domains", [])
    if not isinstance(domains, list) or len(domains) > 64:
        raise ValueError("Quantumult X chain_domains must be an array of at most 64 domain suffixes")
    result["chain_domains"] = []
    for domain in domains:
        if not isinstance(domain, str) or not re.fullmatch(r"(?i)(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", domain):
            raise ValueError("Quantumult X chain domain suffix is invalid")
        if domain.lower() not in result["chain_domains"]:
            result["chain_domains"].append(domain.lower())
    timeout = result["server_check_timeout"]
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 100 <= timeout <= 120000:
        raise ValueError("Quantumult X server_check_timeout must be between 100 and 120000")
    for key in ("profile_img_url", "resource_parser_url"):
        raw = value.get(key, "")
        result[key] = _qx_url(raw, key, https_only=True) if raw else ""
    for key in ("dns_exclusion_list", "excluded_routes", "udp_whitelist", "udp_drop_list"):
        raw = value.get(key, [])
        if not isinstance(raw, list) or len(raw) > 64 or any(not isinstance(item, str) or not item.strip() or any(ord(char) < 32 or char in ",=" for char in item) for item in raw):
            raise ValueError(f"Quantumult X {key} must be a list of safe strings")
        result[key] = list(dict.fromkeys(item.strip() for item in raw))
    fallback = str(result["fallback_udp_policy"]).strip().lower()
    if fallback not in {"direct", "reject", "proxy"}:
        raise ValueError("Quantumult X fallback_udp_policy must be direct, reject, or proxy")
    result["fallback_udp_policy"] = fallback
    checkers = value.get("geo_location_checker", [])
    if not isinstance(checkers, list) or len(checkers) > 2 or any(not isinstance(item, str) for item in checkers):
        raise ValueError("Quantumult X geo_location_checker must contain at most two URLs")
    result["geo_location_checker"] = [_qx_url(item, "geo_location_checker URL") for item in checkers]
    dns = value.get("dns", {})
    if not isinstance(dns, dict) or set(dns) - {"no_system", "no_ipv6", "servers", "server_rules"}:
        raise ValueError("Quantumult X dns settings are invalid")
    for key in ("no_system", "no_ipv6"):
        if type(dns.get(key, False)) is not bool:
            raise ValueError(f"Quantumult X dns {key} must be a boolean")
        result["dns"][key] = dns.get(key, False)
    for key in ("servers", "server_rules"):
        raw = dns.get(key, [])
        if not isinstance(raw, list) or len(raw) > 64 or any(not isinstance(item, str) or not item.strip() or any(ord(char) < 32 for char in item) for item in raw):
            raise ValueError(f"Quantumult X dns {key} must be a list of strings")
        result["dns"][key] = list(dict.fromkeys(item.strip() for item in raw))
    result["server_remote"] = _qx_resource_entries(value.get("server_remote", []), "server_remote")
    result["rewrite_remote"] = _qx_resource_entries(value.get("rewrite_remote", []), "rewrite_remote")
    for key in ("rewrite_local", "http_backend"):
        raw = value.get(key, [])
        if not isinstance(raw, list) or len(raw) > 128 or any(not isinstance(item, str) or not item.strip() or any(ord(char) < 32 for char in item) for item in raw):
            raise ValueError(f"Quantumult X {key} must be a list of strings")
        result[key] = raw
    tasks = value.get("tasks", [])
    if not isinstance(tasks, list) or len(tasks) > 64:
        raise ValueError("Quantumult X tasks must be an array of at most 64 items")
    for task in tasks:
        if not isinstance(task, dict) or set(task) - {"schedule", "url", "tag", "img_url", "enabled"}:
            raise ValueError("Quantumult X task has unsupported fields")
        schedule = _qx_text(task.get("schedule"), "task schedule", max_length=128)
        url = _qx_url(task.get("url"), "task URL", https_only=True)
        tag = _qx_text(task.get("tag", ""), "task tag", max_length=128, allow_empty=True)
        img_url = task.get("img_url", "")
        if img_url and not (isinstance(img_url, str) and (img_url.endswith(".system") or img_url.startswith("https://"))):
            raise ValueError("Quantumult X task img_url must be HTTPS or a system icon")
        enabled = task.get("enabled", True)
        if type(enabled) is not bool or any(char in tag for char in ",="):
            raise ValueError("Quantumult X task fields are invalid")
        result["tasks"].append({"schedule": schedule, "url": url, "tag": tag, "img_url": img_url, "enabled": enabled})
    mitm = value.get("mitm", {})
    if not isinstance(mitm, dict) or set(mitm) - {"hostname", "skip_validating_cert", "passphrase", "p12"}:
        raise ValueError("Quantumult X mitm settings are invalid")
    hosts = mitm.get("hostname", [])
    if not isinstance(hosts, list) or len(hosts) > 256 or any(not isinstance(item, str) or not item.strip() or any(ord(char) < 32 or char in ",=" for char in item) for item in hosts):
        raise ValueError("Quantumult X mitm hostname must be a list of safe strings")
    result["mitm"]["hostname"] = list(dict.fromkeys(item.strip() for item in hosts))
    for key in ("skip_validating_cert",):
        if type(mitm.get(key, False)) is not bool:
            raise ValueError(f"Quantumult X mitm {key} must be a boolean")
        result["mitm"][key] = mitm.get(key, False)
    for key in ("passphrase", "p12"):
        raw = mitm.get(key, "")
        result["mitm"][key] = _qx_text(raw, f"mitm {key}", max_length=4096, allow_empty=True)
    return result


def _normalize_loon_rules(value: object, _depth: int = 0, _budget: list | None = None) -> list[dict]:
    if _budget is None:
        _budget = [0]
    if _depth > 4:
        raise ValueError("Loon logical rules exceed four nesting levels")
    if not isinstance(value, list) or len(value) > 64:
        raise ValueError("Loon rules must be an array of at most 64 items")
    allowed = {"DOMAIN", "DOMAIN-SUFFIX", "DOMAIN-KEYWORD", "DOMAIN-WILDCARD", "IP-CIDR", "IP-CIDR6", "GEOIP", "IP-ASN", "URL-REGEX", "USER-AGENT", "SRC-PORT", "DEST-PORT", "PROTOCOL", "PROCESS-NAME", "PROCESS-PATH", "AND", "OR", "NOT"}
    result = []
    for entry in value:
        _budget[0] += 1
        if _budget[0] > 256:
            raise ValueError("Loon rules exceed 256 total conditions")
        if not isinstance(entry, dict) or set(entry) - {"type", "value", "outbound", "no_resolve", "conditions"}:
            raise ValueError("Loon rule has unsupported fields")
        kind, match, outbound = entry.get("type"), entry.get("value"), entry.get("outbound")
        if not isinstance(kind, str) or kind not in allowed:
            raise ValueError("Loon rule type is invalid")
        if not isinstance(outbound, str) or not outbound.strip() or len(outbound) > 128 or any(ord(c) < 32 or c in ',="' for c in outbound):
            raise ValueError("Loon rule outbound is invalid")
        if kind in {"AND", "OR", "NOT"}:
            children = entry.get("conditions")
            if ("value" in entry or "no_resolve" in entry or not isinstance(children, list)
                    or not 1 <= len(children) <= 8 or (kind == "NOT" and len(children) != 1)):
                raise ValueError("Loon logical rule requires 1 to 8 conditions; NOT requires exactly one")
            normalized = []
            for child in children:
                if not isinstance(child, dict) or "outbound" in child:
                    raise ValueError("Loon logical conditions cannot have an outbound")
                clean = _normalize_loon_rules([{**child, "outbound": "DIRECT"}], _depth + 1, _budget)[0]
                clean.pop("outbound")
                normalized.append(clean)
            result.append({"type": kind, "conditions": normalized, "outbound": outbound.strip()})
            continue
        if "conditions" in entry:
            raise ValueError("Loon conditions are only valid for logical rules")
        if not isinstance(match, str) or not match or len(match) > 256 or match != match.strip() or any(ord(c) < 32 or c in ',"' for c in match):
            raise ValueError("Loon rule value is invalid")
        no_resolve = entry.get("no_resolve", False)
        if not isinstance(no_resolve, bool) or (no_resolve and kind not in {"IP-CIDR", "IP-CIDR6", "GEOIP", "IP-ASN"}):
            raise ValueError("Loon no_resolve is only valid for IP rules")
        if kind in {"IP-CIDR", "IP-CIDR6"}:
            try:
                network = ipaddress.ip_network(match, strict=False)
            except ValueError as exc:
                raise ValueError("Loon rule CIDR is invalid") from exc
            if network.version != (4 if kind == "IP-CIDR" else 6):
                raise ValueError("Loon rule CIDR family does not match its type")
            match = str(network)
        elif kind == "GEOIP":
            if not re.fullmatch(r"[A-Za-z]{2}", match):
                raise ValueError("Loon GEOIP requires a two-letter country code")
            match = match.upper()
        elif kind == "IP-ASN" and (not match.isascii() or not match.isdecimal() or not 1 <= int(match) <= 4294967295):
            raise ValueError("Loon IP-ASN must be a valid ASN number")
        elif kind in {"SRC-PORT", "DEST-PORT"}:
            port_match = re.fullmatch(r"(?:(>=|<=|>|<))?([0-9]{1,5})(?:-([0-9]{1,5}))?", match)
            if not port_match or (port_match.group(1) and port_match.group(3)):
                raise ValueError("Loon port rule is invalid")
            first = int(port_match.group(2))
            last = int(port_match.group(3)) if port_match.group(3) else first
            if not 1 <= first <= last <= 65535:
                raise ValueError("Loon port rule is invalid")
        elif kind == "PROTOCOL":
            match = match.upper()
            if match not in {"HTTP", "HTTPS", "TCP", "QUIC", "STUN", "UDP"}:
                raise ValueError("Loon protocol rule is invalid")
        elif kind.startswith("DOMAIN") and any(c.isspace() or c in "/:" for c in match):
            raise ValueError("Loon domain rule value is invalid")
        result.append({"type": kind, "value": match, "outbound": outbound.strip(), "no_resolve": no_resolve})
    return result


def _normalize_loon_dns(value: object) -> list[str]:
    if not isinstance(value, list) or not 1 <= len(value) <= 8:
        raise ValueError("Loon DNS servers must be an array of 1 to 8 entries")
    result = []
    for server in value:
        if not isinstance(server, str) or server != server.strip():
            raise ValueError("Loon DNS server is invalid")
        if server != "system":
            try:
                server = str(ipaddress.ip_address(server))
            except ValueError as exc:
                raise ValueError("Loon DNS server must be system or a literal IP address") from exc
        if server in result:
            raise ValueError("Loon DNS servers must be unique")
        result.append(server)
    return result


def _normalize_loon_plugins(value: object) -> list[dict]:
    if not isinstance(value, list) or len(value) > 32:
        raise ValueError("Loon plugins must be an array of at most 32 items")
    result = []
    for entry in value:
        result.append(loon_native.resource(entry, policy=True))
    return result


def _normalize_loon_rewrites(value: object) -> list[dict]:
    if not isinstance(value, list) or len(value) > 32:
        raise ValueError("Loon rewrites must be an array of at most 32 items")
    result = []
    for entry in value:
        if not isinstance(entry, dict) or set(entry) != {"pattern", "replacement", "status"}:
            raise ValueError("Loon rewrite requires pattern, replacement, and status")
        pattern, replacement, status = entry["pattern"], entry["replacement"], entry["status"]
        for part in (pattern, replacement):
            if not isinstance(part, str) or not part or len(part) > 1024 or any(c.isspace() or ord(c) < 32 for c in part):
                raise ValueError("Loon rewrite values cannot contain whitespace or control characters")
        if type(status) is not int or status not in {302, 307}:
            raise ValueError("Loon rewrite status must be 302 or 307")
        result.append({"pattern": pattern, "replacement": replacement, "status": status})
    return result


def normalize_rule_policy(value: object) -> dict:
    if value is None or value == {}:
        return {"preset": "full", **copy.deepcopy(RULE_PRESETS["full"]), "region_mode": "select", "service_mode": "select", "icon_set": "configharbor", "dns_preset": "current", "stash_dns_preset": "default", "egern_dns_preset": "default", "egern_geo_preset": "off", "egern_rule_sets": [], "egern_modules": [], "egern_url_rewrites": [], "egern_rules": [], "egern_policy_groups": [], "egern_settings": {}, "loon_rules": [], "loon_geo_preset": "off", "loon_rule_sets": [], "loon_dns_servers": ["system", "223.5.5.5", "119.29.29.29"], "loon_plugins": [], "loon_rewrites": [], "loon_settings": loon_native.normalize_settings({}), "quantumult_x_filters": _normalize_quantumult_x_filters(copy.deepcopy(QUANTUMULT_X_DEFAULT_FILTERS)), "quantumult_x_settings": _normalize_quantumult_x_settings(copy.deepcopy(QUANTUMULT_X_DEFAULT_SETTINGS)), "custom_node_groups": [], "service_node_groups": {}}
    if not isinstance(value, dict):
        raise ValueError("rule policy must be an object")
    preset = str(value.get("preset", "custom")).strip().lower()
    if preset in RULE_PRESETS:
        base = copy.deepcopy(RULE_PRESETS[preset])
    elif preset == "custom":
        base = copy.deepcopy(RULE_PRESETS["full"])
    else:
        raise ValueError("rule policy preset is invalid")
    services = value.get("services", base["services"]) if preset == "custom" else base["services"]
    if not isinstance(services, list) or len(services) > len(SERVICE_NAMES):
        raise ValueError("rule policy services is invalid")
    services = list(dict.fromkeys(str(item).strip() for item in services))
    if any(item not in SERVICE_NAMES for item in services):
        raise ValueError("rule policy contains an unknown service group")
    service_order = value.get("service_order", [])
    if not isinstance(service_order, list) or any(not isinstance(item, str) or item not in services for item in service_order) or len(set(service_order)) != len(service_order):
        raise ValueError("service_order must contain unique selected service groups")
    if service_order and preset != "custom":
        raise ValueError("service_order requires the custom preset")
    regions = value.get("regions", base["regions"]) if preset == "custom" else base["regions"]
    if not isinstance(regions, list) or any(item not in REGION_NAMES for item in regions):
        raise ValueError("rule policy contains an unknown region group")
    region_mode = str(value.get("region_mode", "select")).strip().lower()
    service_mode = str(value.get("service_mode", "select")).strip().lower()
    valid_modes = {"select", "url-test", "load-balance", "fallback"}
    if region_mode not in valid_modes or service_mode not in valid_modes:
        raise ValueError("rule group mode must be select, url-test, load-balance, or fallback")
    icon_set = str(value.get("icon_set", "configharbor")).strip().lower()
    if icon_set not in ICON_SETS:
        raise ValueError("rule policy icon_set is invalid")
    dns_preset = str(value.get("dns_preset", "current")).strip().lower()
    if dns_preset not in DNS_PRESETS:
        raise ValueError("rule policy dns_preset is invalid")
    stash_dns_preset = str(value.get("stash_dns_preset", "default")).strip().lower()
    if stash_dns_preset not in STASH_DNS_PRESETS:
        raise ValueError("rule policy stash_dns_preset is invalid")
    egern_dns_preset = str(value.get("egern_dns_preset", "default")).strip().lower()
    if egern_dns_preset not in EGERN_DNS_PRESETS:
        raise ValueError("rule policy egern_dns_preset is invalid")
    egern_geo_preset = value.get("egern_geo_preset", "off")
    if egern_geo_preset not in ("off", "cn_ip"):
        raise ValueError("rule policy egern_geo_preset is invalid")
    egern_rule_sets = _normalize_egern_rule_sets(value.get("egern_rule_sets", []))
    egern_modules = _normalize_egern_modules(value.get("egern_modules", []))
    egern_url_rewrites = _normalize_egern_url_rewrites(value.get("egern_url_rewrites", []))
    egern_rules = _normalize_egern_rules(value.get("egern_rules", []))
    egern_policy_groups = _normalize_egern_policy_groups(value.get("egern_policy_groups", []))
    egern_settings = _normalize_egern_settings(value.get("egern_settings", {}))
    loon_rule_sets = _normalize_loon_rule_sets(value.get("loon_rule_sets", []))
    quantumult_x_filters = _normalize_quantumult_x_filters(value.get("quantumult_x_filters", []))
    quantumult_x_settings = _normalize_quantumult_x_settings(value.get("quantumult_x_settings", {}))
    loon_rules = _normalize_loon_rules(value.get("loon_rules", []))
    loon_dns_servers = _normalize_loon_dns(value.get("loon_dns_servers", ["system", "223.5.5.5", "119.29.29.29"]))
    loon_plugins = _normalize_loon_plugins(value.get("loon_plugins", []))
    loon_rewrites = _normalize_loon_rewrites(value.get("loon_rewrites", []))
    loon_settings = loon_native.normalize_settings(value.get("loon_settings", {}))
    loon_geo_preset = value.get("loon_geo_preset", "off")
    if loon_geo_preset not in ("off", "cn_ip"):
        raise ValueError("rule policy loon_geo_preset is invalid")
    custom_node_groups = _normalize_custom_node_groups(value.get("custom_node_groups", []))
    service_node_groups = _normalize_service_node_groups(value.get("service_node_groups", {}), services, custom_node_groups)
    return {"preset": preset, "services": services, "service_order": service_order, "regions": list(dict.fromkeys(regions)), "region_mode": region_mode, "service_mode": service_mode, "icon_set": icon_set, "dns_preset": dns_preset, "stash_dns_preset": stash_dns_preset, "egern_dns_preset": egern_dns_preset, "egern_geo_preset": egern_geo_preset, "egern_rule_sets": egern_rule_sets, "egern_modules": egern_modules, "egern_url_rewrites": egern_url_rewrites, "egern_rules": egern_rules, "egern_policy_groups": egern_policy_groups, "egern_settings": egern_settings, "loon_rules": loon_rules, "loon_geo_preset": loon_geo_preset, "loon_rule_sets": loon_rule_sets, "loon_dns_servers": loon_dns_servers, "loon_plugins": loon_plugins, "loon_rewrites": loon_rewrites, "loon_settings": loon_settings, "quantumult_x_filters": quantumult_x_filters, "quantumult_x_settings": quantumult_x_settings, "custom_node_groups": custom_node_groups, "service_node_groups": service_node_groups, "include_c_trader": bool(value.get("include_c_trader", base["include_c_trader"])), "include_mt5": bool(value.get("include_mt5", base.get("include_mt5", True))), "include_geo": bool(value.get("include_geo", base["include_geo"])), "include_ads": bool(value.get("include_ads", base["include_ads"]))}


def _ordered_services(policy: dict) -> list:
    order = policy.get("service_order", [])
    if not order:
        return SERVICES
    rank = {name: index for index, name in enumerate(order)}
    return sorted(SERVICES, key=lambda item: rank.get(item[0], len(rank)))


def _apply_dns_preset(dns: dict, preset: str) -> None:
    if preset == "myclash":
        domestic_dns = ["223.5.5.5#DIRECT", "119.29.29.29#DIRECT"]
        foreign_dns = [
            "https://cloudflare-dns.com/dns-query#节点选择",
            "https://dns.google/dns-query#节点选择",
        ]
        dns["nameserver"] = foreign_dns
        dns["nameserver-policy"] = {
            "geosite:cn": domestic_dns,
            "geosite:geolocation-!cn": foreign_dns,
        }
        dns["direct-nameserver"] = domestic_dns
        dns["direct-nameserver-follow-policy"] = True
    elif preset == "proxy-all":
        proxied_dns = [
            "https://cloudflare-dns.com/dns-query#节点选择",
            "https://dns.google/dns-query#节点选择",
        ]
        dns["nameserver"] = proxied_dns
        dns.pop("nameserver-policy", None)
        dns["direct-nameserver"] = proxied_dns
        dns["direct-nameserver-follow-policy"] = False


def normalize_endpoint_overrides(value: object) -> list[dict]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 8:
        raise ValueError("endpoint_overrides must be a list of at most 8 items")
    result = []
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("endpoint override entries must be objects")
        addresses = item.get("addresses", [])
        if not isinstance(addresses, list) or not addresses or len(addresses) > 32:
            raise ValueError("endpoint override addresses must contain 1 to 32 items")
        clean_addresses = []
        for address in addresses:
            address = str(address).strip()
            if not address or len(address) > 253 or any(ch in address for ch in "\r\n/?#"):
                raise ValueError("endpoint override address is invalid")
            try:
                ipaddress.ip_address(address)
            except ValueError:
                if not re.fullmatch(r"(?i)(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?)", address):
                    raise ValueError("endpoint override address must be an IP or hostname")
            clean_addresses.append(address)
        transport = str(item.get("transport", "ws")).strip().lower()
        if transport not in {"ws", "any"}:
            raise ValueError("endpoint override transport must be ws or any")
        raw_mode = item.get("mode")
        if raw_mode is None:
            raw_mode = "expand" if item.get("expand_addresses", item.get("expand", False)) else "replace"
        mode = str(raw_mode).strip().lower()
        if mode not in {"replace", "expand"}:
            raise ValueError("endpoint override mode must be replace or expand")
        name_suffix = str(item.get("name_suffix", "")).strip()
        if len(name_suffix) > 64 or any(ch in name_suffix for ch in "\r\n"):
            raise ValueError("endpoint override name suffix is invalid")
        raw_name_exact = item.get("name_exact", [])
        if raw_name_exact is None:
            raw_name_exact = []
        if not isinstance(raw_name_exact, list) or len(raw_name_exact) > 128:
            raise ValueError("endpoint override name_exact must be a list of at most 128 items")
        name_exact = []
        for exact_name in raw_name_exact:
            exact_name = str(exact_name).strip()
            if not exact_name or len(exact_name) > 256 or any(ch in exact_name for ch in "\r\n"):
                raise ValueError("endpoint override exact node name is invalid")
            if exact_name not in name_exact:
                name_exact.append(exact_name)
        server_regex = str(item.get("server_regex", "")).strip()
        name_regex = str(item.get("name_regex", "")).strip()
        for pattern in (server_regex, name_regex):
            if pattern:
                if len(pattern) > 256:
                    raise ValueError("endpoint override regex is too long")
                try:
                    re.compile(pattern)
                except re.error as exc:
                    raise ValueError(f"invalid endpoint override regex: {exc}") from exc
        result.append({"addresses": clean_addresses, "transport": transport, "mode": mode, "name_suffix": name_suffix, "name_exact": name_exact, "server_regex": server_regex, "name_regex": name_regex})
    return result

# These are exact hosts on purpose.  A DOMAIN-SUFFIX rule for ctrader.com
# would also catch app.ctrader.com/openapi.ctrader.com, which are used by the
# trading application/API and should stay direct for this user's workflow.
CTRADER_PLUGIN_DOMAINS = [
    "ctrader.com",
    "www.ctrader.com",
    "plugins.ctrader.com",
    "community.ctrader.com",
    "help.ctrader.com",
    "blog.ctrader.com",
    "creator.ctrader.com",
    "cdn.ctrader.com",
    "plist.ctrader.com",
    "config.ctradercloud.com",
    "mobile-store.ctrader.com",
    "stats.ctrader.com",
    "bundle.spotware.com",
    "go.spotware.com",
    "spotware.com",
    "www.spotware.com",
    "market-prod-23f4d22-e289.s3.amazonaws.com",
]
CTRADER_DIRECT_DOMAINS = [
    "app.ctrader.com",
    "openapi.ctrader.com",
    "connect.ctrader.com",
    "api.ctrader.com",
    "id.ctrader.com",
    "live.ctrader.com",
    "demo.ctrader.com",
    "live1.p.ctrader.com",
    "live.ctraderapi.com",
    "demo.ctraderapi.com",
]
PEPPERSTONE_MT5_DOMAINS = [
    "mt5-1.pepperstone.com",
    "mt5-demo01.pepperstone.com",
]


def parse_subscription(raw: bytes) -> dict:
    text = raw.decode("utf-8-sig")
    try:
        value = safe_yaml.load(text)
    except yaml.YAMLError:
        value = None
    if isinstance(value, dict) and isinstance(value.get("proxies"), list):
        if not value["proxies"]:
            raise ValueError("subscription returned no proxies")
        return value
    # Many providers return a plain text list of vless://, trojan://, ss://,
    # or other supported URIs. Keep this parser bounded and reuse the same
    # strict URI validation as manual node sources.
    return parse_node_links(text)


def _node_name(parsed: urllib.parse.ParseResult, query: dict[str, list[str]]) -> str:
    return urllib.parse.unquote(parsed.fragment or query.get("remark", [""])[0] or parsed.hostname or "节点")


def _int_query(query: dict[str, list[str]], key: str, default: int) -> int:
    try:
        return int(query.get(key, [str(default)])[0])
    except ValueError:
        return default


def _parse_vless(parsed: urllib.parse.ParseResult) -> dict:
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    proxy = {
        "type": "vless",
        "name": _node_name(parsed, query),
        "server": parsed.hostname,
        "port": parsed.port or 443,
        "uuid": urllib.parse.unquote(parsed.username or ""),
        "udp": True,
        "encryption": query.get("encryption", ["none"])[0] or "none",
    }
    flow = query.get("flow", [""])[0]
    if flow:
        proxy["flow"] = flow
    security = query.get("security", [""])[0].lower()
    if security not in {"", "none", "tls", "reality"}:
        raise ValueError("unsupported vless security")
    if security in {"tls", "reality"}:
        proxy["tls"] = True
        proxy["servername"] = query.get("sni", [parsed.hostname])[0]
        proxy["client-fingerprint"] = query.get("fp", [""])[0] or query.get("fingerprint", [""])[0]
        proxy["skip-cert-verify"] = query.get("allowInsecure", ["0"])[0] in {"1", "true"}
        if query.get("alpn", [""])[0]:
            proxy["alpn"] = [item.strip() for item in query["alpn"][0].split(",") if item.strip()]
    if security == "reality":
        proxy["reality-opts"] = {
            "public-key": query.get("pbk", [""])[0],
            "short-id": query.get("sid", [""])[0],
        }
    network = query.get("type", [""])[0].lower()
    if network == "ws":
        headers = {}
        host = query.get("host", [""])[0]
        if host:
            headers["Host"] = host
        proxy["network"] = "ws"
        proxy["ws-opts"] = {"path": query.get("path", ["/"])[0], "headers": headers}
    elif network == "grpc":
        proxy["network"] = "grpc"
        proxy["grpc-opts"] = {
            "grpc-service-name": query.get("serviceName", query.get("service_name", query.get("path", [""])))[0],
            **({"grpc-user-agent": query["userAgent"][0]} if query.get("userAgent", [""])[0] else {}),
        }
    elif network == "http":
        host = query.get("host", [""])[0]
        proxy["network"] = "http"
        proxy["http-opts"] = {"method": "GET", "path": [query.get("path", ["/"])[0]],
                              "headers": {"Host": [host]} if host else {}}
    elif network == "h2":
        host = query.get("host", [""])[0]
        proxy["network"] = "h2"
        proxy["h2-opts"] = {"path": query.get("path", ["/"])[0], "host": [host] if host else []}
    elif network in {"httpupgrade", "http-upgrade"}:
        proxy["network"] = "httpupgrade"
        proxy["http-upgrade-opts"] = {"path": query.get("path", ["/"])[0], "host": query.get("host", [""])[0]}
    elif network in {"xhttp", "splithttp", "split-http"}:
        if query.get("extra", [""])[0]:
            raise ValueError("VLESS XHTTP extra is not supported by the node parser")
        proxy["network"] = "xhttp"
        proxy["xhttp-opts"] = {key: query.get(key, [""])[0] for key in ("path", "mode", "host") if query.get(key, [""])[0]}
    elif network not in {"", "tcp"}:
        raise ValueError(f"unsupported vless transport: {network}")
    return proxy


def _parse_ss(parsed: urllib.parse.ParseResult) -> dict:
    raw = parsed.netloc
    if "@" in raw:
        userinfo, hostport = raw.rsplit("@", 1)
        decoded = urllib.parse.unquote(userinfo)
        if ":" not in decoded:
            try:
                decoded = base64.urlsafe_b64decode(decoded + "=" * (-len(decoded) % 4)).decode("utf-8")
            except (ValueError, UnicodeDecodeError) as exc:
                raise ValueError("invalid ss link credentials") from exc
    else:
        decoded = ""
        hostport = ""
        try:
            decoded = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode()
            decoded, hostport = decoded.rsplit("@", 1)
        except Exception as exc:
            raise ValueError("invalid ss link") from exc
    if ":" not in decoded or not hostport:
        raise ValueError("invalid ss link credentials")
    method, password = decoded.split(":", 1)
    parsed_host = urllib.parse.urlsplit("//" + hostport)
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    result = {
        "type": "ss",
        "name": _node_name(parsed, query),
        "server": parsed_host.hostname,
        "port": parsed_host.port or 443,
        "cipher": method,
        "password": password,
        "udp": True,
    }
    for field in ("tfo", "block_quic"):
        if field in query:
            result[field] = query[field][0].lower() in {"1", "true", "yes"}
    for field in ("ip_version", "udp_port"):
        if query.get(field, [""])[0]:
            result[field] = query[field][0] if field == "ip_version" else _int_query(query, field, 0)
    plugins = query.get("plugin", [])
    if len(plugins) > 1:
        raise ValueError("multiple Shadowsocks plugins are unsupported")
    if plugins:
        parts = plugins[0].split(";")
        if not parts[0]:
            raise ValueError("Shadowsocks plugin name is required")
        name = "obfs" if parts[0] in {"obfs-local", "simple-obfs"} else parts[0]
        opts = {}
        for part in parts[1:]:
            key, separator, value = part.partition("=")
            if not key or key in opts:
                raise ValueError("invalid Shadowsocks plugin option")
            opts[key] = value if separator else True
        if name == "obfs":
            mapped = {}
            for key, value in opts.items():
                key = {"obfs": "mode", "obfs-host": "host", "obfs-uri": "uri"}.get(key, key)
                if key in mapped:
                    raise ValueError("duplicate Shadowsocks plugin option")
                mapped[key] = value
            opts = mapped
        result["plugin"] = name
        result["plugin-opts"] = opts
    return result


def _parse_hysteria2(parsed: urllib.parse.ParseResult) -> dict:
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    result = {
        "type": "hysteria2",
        "name": _node_name(parsed, query),
        "server": parsed.hostname,
        "port": parsed.port or 443,
        "password": urllib.parse.unquote(parsed.username or ""),
        "sni": query.get("sni", [parsed.hostname])[0],
        "skip-cert-verify": query.get("insecure", ["0"])[0] in {"1", "true"},
        "udp": True,
    }
    for field, aliases in {"obfs": ("obfs",), "obfs-password": ("obfs-password", "obfs_password", "obfsPassword")}.items():
        for alias in aliases:
            if query.get(alias, [""])[0]:
                result[field] = query[alias][0]
                break
    for field, aliases in {
        "fingerprint_sha256": ("fingerprint_sha256", "pinSHA256"),
        "port_hopping": ("port_hopping", "mport"),
        "port_hopping_interval": ("port_hopping_interval", "hop_interval"),
        "bandwidth": ("bandwidth",),
    }.items():
        for alias in aliases:
            if query.get(alias, [""])[0]:
                result[field] = query[alias][0]
                break
    for field in ("tfo", "block_quic"):
        if field in query:
            result[field] = query[field][0].lower() in {"1", "true", "yes"}
    if query.get("ip_version", [""])[0]:
        result["ip_version"] = query["ip_version"][0]
    if query.get("alpn", [""])[0]:
        result["alpn"] = [value for value in query["alpn"][0].split(",") if value]
    return result


def _parse_hysteria(parsed: urllib.parse.ParseResult) -> dict:
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    if not parsed.hostname:
        raise ValueError("hysteria server is required")
    proxy = {
        "type": "hysteria",
        "name": _node_name(parsed, query),
        "server": parsed.hostname,
        "port": parsed.port or 443,
        "tls": True,
        "udp": True,
    }
    auth = urllib.parse.unquote(parsed.username or "") or query.get("auth", query.get("auth_str", [""]))[0]
    if auth:
        proxy["auth-str"] = auth
    for field, aliases in {
        "auth-str": ("auth", "auth_str", "auth-str"),
        "obfs": ("obfs",),
        "obfs-password": ("obfs-password", "obfs_password"),
        "protocol": ("protocol",),
        "up": ("upmbps", "up_mbps", "up"),
        "down": ("downmbps", "down_mbps", "down"),
        "recv-window-conn": ("recv_window_conn", "recv-window-conn"),
        "recv-window": ("recv_window", "recv-window"),
    }.items():
        for alias in aliases:
            value = query.get(alias, [""])[0]
            if value:
                proxy[field] = value
                break
    for field, aliases in {"sni": ("sni", "peer"), "alpn": ("alpn",)}.items():
        value = query.get(aliases[0], query.get(aliases[-1], [""]))[0]
        if value:
            proxy[field] = [part for part in value.split(",") if part] if field == "alpn" else value
    proxy["skip-cert-verify"] = query.get("insecure", ["0"])[0].lower() in {"1", "true", "yes"}
    for field, aliases in {"disable-mtu-discovery": ("disable_mtu_discovery", "disable-mtu-discovery")}.items():
        value = next((query[key][0] for key in aliases if key in query), "")
        if value:
            proxy[field] = value.lower() in {"1", "true", "yes"}
    return proxy


def _parse_trusttunnel(parsed: urllib.parse.ParseResult) -> dict:
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    if not parsed.hostname:
        raise ValueError("TrustTunnel server is required")
    username = urllib.parse.unquote(parsed.username or "")
    password = urllib.parse.unquote(parsed.password or "")
    transport = query.get("transport", query.get("type", ["http2"]))[0].lower()
    if transport not in {"http2", "http3"}:
        raise ValueError("TrustTunnel transport must be http2 or http3")
    return {
        "type": "trusttunnel", "name": _node_name(parsed, query), "server": parsed.hostname,
        "port": parsed.port or 443, "username": username, "password": password,
        "trusttunnel": {"transport": transport,
                        "client_random": query.get("client_random", [""])[0],
                        "anti_dpi": query.get("anti_dpi", ["0"])[0].lower() in {"1", "true", "yes"}},
    }


def _parse_minewire(parsed: urllib.parse.ParseResult) -> dict:
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    if not parsed.hostname:
        raise ValueError("Minewire server is required")
    mode = query.get("mode", ["fast"])[0].lower()
    if mode not in {"fast", "realistic"}:
        raise ValueError("Minewire mode must be fast or realistic")
    options = {"mode": mode}
    for field, aliases in {
        "realistic_bandwidth_kb": ("realistic_bandwidth_kb", "bandwidth"),
        "realistic_burst_kb": ("realistic_burst_kb", "burst"),
    }.items():
        value = next((query[key][0] for key in aliases if query.get(key, [""])[0]), "")
        if value:
            try:
                number = int(value)
            except ValueError as exc:
                raise ValueError(f"Minewire {field} must be a positive integer") from exc
            if number <= 0:
                raise ValueError(f"Minewire {field} must be a positive integer")
            options[field] = number
    return {"type": "minewire", "name": _node_name(parsed, query), "server": parsed.hostname,
            "port": parsed.port or 25565, "password": urllib.parse.unquote(parsed.username or ""),
            "minewire": options}


def _decode_base64_json(value: str) -> dict:
    try:
        decoded = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)).decode("utf-8-sig")
        result = json.loads(decoded)
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid vmess base64 JSON") from exc
    if not isinstance(result, dict):
        raise ValueError("vmess payload must be a JSON object")
    return result


def _parse_vmess(parsed: urllib.parse.ParseResult) -> dict:
    payload = _decode_base64_json(parsed.netloc + parsed.path)
    server = str(payload.get("add", "")).strip()
    if not server:
        raise ValueError("vmess server is required")
    try:
        port = int(payload.get("port", 443))
    except (TypeError, ValueError) as exc:
        raise ValueError("vmess port is invalid") from exc
    uuid = str(payload.get("id", "")).strip()
    if not uuid:
        raise ValueError("vmess UUID is required")
    network = str(payload.get("net", "tcp")).lower()
    proxy = {
        "type": "vmess",
        "name": str(payload.get("ps") or server),
        "server": server,
        "port": port,
        "uuid": uuid,
        "alterId": int(payload.get("aid") or 0),
        "cipher": str(payload.get("scy") or "auto"),
        "udp": True,
        "network": network,
    }
    tls_name = str(payload.get("sni") or payload.get("host") or server)
    if str(payload.get("tls", "")).lower() not in {"", "none", "false", "0"}:
        proxy["tls"] = True
        proxy["servername"] = tls_name
        insecure = payload.get("insecure", payload.get("allowInsecure", False))
        proxy["skip-cert-verify"] = str(insecure).lower() in {"1", "true", "yes"}
        if payload.get("fp"):
            proxy["client-fingerprint"] = str(payload["fp"])
        if payload.get("alpn"):
            proxy["alpn"] = [item for item in str(payload["alpn"]).split(",") if item]
    if network == "ws":
        host = str(payload.get("host") or payload.get("sni") or "")
        proxy["ws-opts"] = {"path": str(payload.get("path") or "/"), "headers": {"Host": host} if host else {}}
    elif network == "grpc":
        service_name = str(payload.get("path") or payload.get("serviceName") or "")
        proxy["grpc-opts"] = {
            "grpc-service-name": service_name,
            **({"grpc-user-agent": str(payload["userAgent"])} if payload.get("userAgent") else {}),
        }
    elif network == "http":
        host = str(payload.get("host") or payload.get("sni") or "")
        proxy["http-opts"] = {"method": "GET", "path": [str(payload.get("path") or "/")], "headers": {"Host": [host]} if host else {}}
    elif network == "h2":
        host = str(payload.get("host") or payload.get("sni") or "")
        proxy["h2-opts"] = {"path": str(payload.get("path") or "/"), "host": [host] if host else []}
    elif network != "tcp":
        raise ValueError(f"unsupported vmess transport: {network}")
    return proxy


def _parse_trojan(parsed: urllib.parse.ParseResult) -> dict:
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    if not parsed.hostname or not parsed.username:
        raise ValueError("trojan server and password are required")
    proxy = {
        "type": "trojan",
        "name": _node_name(parsed, query),
        "server": parsed.hostname,
        "port": parsed.port or 443,
        "password": urllib.parse.unquote(parsed.username),
        "sni": query.get("sni", [parsed.hostname])[0],
        "skip-cert-verify": query.get("allowInsecure", ["0"])[0].lower() in {"1", "true", "yes"},
        "udp": True,
    }
    security = query.get("security", ["tls"])[0].lower() or "tls"
    if security not in {"tls", "reality"}:
        raise ValueError("unsupported trojan security")
    if security == "reality":
        proxy["reality-opts"] = {"public-key": query.get("pbk", [""])[0], "short-id": query.get("sid", [""])[0]}
    fingerprint = query.get("fp", query.get("fingerprint", [""]))[0]
    if fingerprint:
        proxy["client-fingerprint"] = fingerprint
    fingerprint_sha256 = query.get("fingerprint_sha256", [""])[0]
    if fingerprint_sha256:
        proxy["fingerprint_sha256"] = fingerprint_sha256
    alpn = query.get("alpn", [""])[0]
    if alpn:
        proxy["alpn"] = [item for item in alpn.split(",") if item]
    network = query.get("type", [""])[0].lower()
    if network == "ws":
        host = query.get("host", [""])[0]
        proxy["network"] = "ws"
        proxy["ws-opts"] = {"path": query.get("path", ["/"])[0], "headers": {"Host": host} if host else {}}
    elif network and network not in {"tcp", "grpc"}:
        raise ValueError(f"unsupported trojan transport: {network}")
    if network == "grpc":
        proxy["network"] = "grpc"
        proxy["grpc-opts"] = {"grpc-service-name": query.get("serviceName", query.get("path", [""]))[0]}
    return proxy


def _parse_tuic(parsed: urllib.parse.ParseResult) -> dict:
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    uuid = urllib.parse.unquote(parsed.username or "")
    password = urllib.parse.unquote(parsed.password or "")
    if not parsed.hostname or not uuid or not password:
        raise ValueError("tuic server, UUID, and password are required")
    alpn = [item for item in query.get("alpn", [""])[0].split(",") if item]
    proxy = {
        "type": "tuic",
        "name": _node_name(parsed, query),
        "server": parsed.hostname,
        "port": parsed.port or 443,
        "uuid": uuid,
        "password": password,
        "sni": query.get("sni", [parsed.hostname])[0],
        "skip-cert-verify": query.get("insecure", query.get("allowInsecure", ["0"]))[0].lower() in {"1", "true", "yes"},
        "alpn": alpn,
        "congestion_control": query.get("congestion_control", [""])[0] or query.get("congestion-controller", [""])[0],
        "udp_relay_mode": query.get("udp-relay-mode", query.get("udp_relay_mode", ["native"]))[0] or "native",
    }
    for field, query_key in (("zero_rtt", "zero-rtt"), ("reduce_rtt", "reduce-rtt"), ("fast_open", "fast-open"), ("disable_sni", "disable-sni")):
        if query_key in query:
            proxy[field] = query[query_key][0].lower() in {"1", "true", "yes"}
    for field in ("fingerprint_sha256", "port_hopping", "port_hopping_interval", "tfo", "block_quic", "ip_version"):
        if query.get(field, [""])[0]:
            value = query[field][0]
            proxy[field] = value.lower() in {"1", "true", "yes"} if field in {"tfo", "block_quic"} else value
    return proxy


def _parse_anytls(parsed: urllib.parse.ParseResult) -> dict:
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    password = urllib.parse.unquote(parsed.username or "")
    if not parsed.hostname or not password:
        raise ValueError("anytls server and password are required")
    proxy = {
        "type": "anytls",
        "name": _node_name(parsed, query),
        "server": parsed.hostname,
        "port": parsed.port or 443,
        "password": password,
        "sni": query.get("sni", query.get("servername", [parsed.hostname]))[0],
        "skip-cert-verify": query.get("insecure", query.get("allowInsecure", ["0"]))[0].lower() in {"1", "true", "yes"},
        "alpn": [item for item in query.get("alpn", [""])[0].split(",") if item],
    }
    if query.get("fingerprint_sha256", [""])[0]:
        proxy["fingerprint_sha256"] = query["fingerprint_sha256"][0]
    for internal, aliases in {
        "idle-session-check-interval": ("idle-session-check-interval", "idle_session_check_interval"),
        "idle-session-timeout": ("idle-session-timeout", "idle_session_timeout"),
        "min-idle-session": ("min-idle-session", "min_idle_session"),
    }.items():
        for alias in aliases:
            if alias in query and query[alias][0] != "":
                proxy[internal] = query[alias][0]
                break
    return proxy


def _parse_http_proxy(parsed: urllib.parse.ParseResult) -> dict:
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    if not parsed.hostname:
        raise ValueError("http proxy server is required")
    proxy = {
        "type": "http",
        "name": _node_name(parsed, query),
        "server": parsed.hostname,
        "port": parsed.port or 8080,
        "username": urllib.parse.unquote(parsed.username or ""),
        "password": urllib.parse.unquote(parsed.password or ""),
    }
    if query.get("tls", ["0"])[0].lower() in {"1", "true", "yes"} or parsed.scheme.lower() == "https":
        proxy["tls"] = True
        proxy["servername"] = query.get("sni", [parsed.hostname])[0]
        proxy["skip-cert-verify"] = query.get("insecure", ["0"])[0].lower() in {"1", "true", "yes"}
    return proxy


def _parse_socks_proxy(parsed: urllib.parse.ParseResult) -> dict:
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    if not parsed.hostname:
        raise ValueError("socks proxy server is required")
    scheme = parsed.scheme.lower()
    version = "4" if scheme == "socks4" else "5"
    result = {
        "type": "socks",
        "name": _node_name(parsed, query),
        "server": parsed.hostname,
        "port": parsed.port or 1080,
        "username": urllib.parse.unquote(parsed.username or ""),
        "password": urllib.parse.unquote(parsed.password or ""),
        "version": version,
        "udp": version == "5",
    }
    if query.get("tls", ["0"])[0].lower() in {"1", "true", "yes"}:
        if version != "5":
            raise ValueError("SOCKS4 TLS is unsupported")
        result["tls"] = True
        result["sni"] = query.get("sni", [parsed.hostname])[0]
        result["skip-cert-verify"] = query.get("insecure", ["0"])[0].lower() in {"1", "true", "yes"}
    return result


def _parse_wireguard(parsed: urllib.parse.ParseResult) -> dict:
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    private_key = urllib.parse.unquote(parsed.username or "")
    public_key = query.get("publickey", query.get("public-key", [""]))[0]
    if not parsed.hostname or not private_key or not public_key:
        raise ValueError("wireguard server, private key, and peer public key are required")
    addresses = query.get("address", query.get("ip", ["10.0.0.2/32"]))[0]
    allowed_ips = query.get("allowedips", query.get("allowed-ips", ["0.0.0.0/0,::/0"]))[0]
    local_addresses = {}
    for address in addresses.split(","):
        address = address.strip()
        try:
            version = ipaddress.ip_interface(address).version
        except ValueError as exc:
            raise ValueError("wireguard address is invalid") from exc
        if version in local_addresses:
            raise ValueError("wireguard supports at most one address per IP version")
        local_addresses[version] = address
    proxy = {
        "type": "wireguard",
        "name": _node_name(parsed, query),
        "server": parsed.hostname,
        "port": parsed.port or 51820,
        "private-key": private_key,
        "public-key": public_key,
        "allowed-ips": [item.strip() for item in allowed_ips.split(",") if item.strip()],
        "udp": True,
    }
    if 4 in local_addresses:
        proxy["ip"] = local_addresses[4]
    if 6 in local_addresses:
        proxy["ipv6"] = local_addresses[6]
    for key, aliases in {
        "pre-shared-key": ("presharedkey", "pre-shared-key"),
        "mtu": ("mtu",),
        "persistent-keepalive": ("keepalive", "persistent-keepalive"),
    }.items():
        for alias in aliases:
            if alias in query and query[alias][0] != "":
                proxy[key] = query[alias][0]
                break
    if query.get("reserved", [""])[0]:
        try:
            proxy["reserved"] = [int(item.strip()) for item in query["reserved"][0].split(",")]
        except ValueError as exc:
            raise ValueError("wireguard reserved must be comma-separated bytes") from exc
    return proxy


def parse_node_links(text: str) -> dict:
    proxies = []
    errors = []
    for line_no, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            parsed = urllib.parse.urlparse(line)
            scheme = parsed.scheme.lower()
            if scheme == "vless":
                proxy = _parse_vless(parsed)
            elif scheme == "hysteria":
                proxy = _parse_hysteria(parsed)
            elif scheme in {"trusttunnel", "tt"}:
                proxy = _parse_trusttunnel(parsed)
            elif scheme in {"minewire", "mw"}:
                proxy = _parse_minewire(parsed)
            elif scheme == "ss":
                proxy = _parse_ss(parsed)
            elif scheme in {"hysteria2", "hy2"}:
                proxy = _parse_hysteria2(parsed)
            elif scheme == "vmess":
                proxy = _parse_vmess(parsed)
            elif scheme == "trojan":
                proxy = _parse_trojan(parsed)
            elif scheme == "tuic":
                proxy = _parse_tuic(parsed)
            elif scheme == "anytls":
                proxy = _parse_anytls(parsed)
            elif scheme in {"http", "https"}:
                proxy = _parse_http_proxy(parsed)
            elif scheme in {"socks", "socks5", "socks5h", "socks4"}:
                proxy = _parse_socks_proxy(parsed)
            elif scheme == "wireguard":
                proxy = _parse_wireguard(parsed)
            elif scheme == "base64":
                decoded = base64.b64decode(parsed.netloc + parsed.path + "=" * (-len(parsed.netloc + parsed.path) % 4)).decode("utf-8")
                nested = parse_node_links(decoded)
                proxies.extend(nested["proxies"])
                continue
            else:
                raise ValueError(f"unsupported scheme: {scheme or 'empty'}")
            if not proxy.get("server"):
                raise ValueError("missing server")
            proxy_type = proxy.get("type")
            if proxy_type in {"http", "socks"}:
                # HTTP and SOCKS endpoints may intentionally be anonymous.
                pass
            elif proxy_type == "wireguard":
                if not proxy.get("private-key") or not proxy.get("public-key"):
                    raise ValueError("missing WireGuard credentials")
            elif proxy_type == "hysteria":
                pass
            elif not proxy.get("uuid") and not proxy.get("password"):
                raise ValueError("missing server or credentials")
            proxies.append(proxy)
        except Exception as exc:
            errors.append(f"line {line_no}: {exc}")
    if not proxies:
        raise ValueError("no valid node links found")
    if errors:
        raise ValueError("; ".join(errors[:5]))
    return {"proxies": proxies}


def download(url: str) -> dict:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "FlClash-config-builder/1.0"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return parse_subscription(response.read())


def normalize_proxies(source: dict) -> list[dict]:
    """Copy nodes and repair the handful of broken display names in the feed."""
    proxies = []
    used_names: set[str] = set()
    endpoint_overrides = normalize_endpoint_overrides(source.get("_endpoint_overrides"))
    max_output_nodes = source.get("_max_normalized_nodes")
    if max_output_nodes is not None:
        max_output_nodes = int(max_output_nodes)
    for index, original in enumerate(source["proxies"], 1):
        original_proxy = copy.deepcopy(original)
        original_proxy["_node_id"] = original_proxy.get("_node_id") or node_fingerprint(original_proxy)
        name = str(original_proxy.get("name", f"节点-{index}"))
        match_name = name
        original_server = str(original_proxy.get("server", ""))
        network = str(original_proxy.get("network", "")).lower()
        if "�" in name or name.startswith("���") or name.startswith("����"):
            if name.startswith("TW-reality-V6"):
                name = "TW-reality-V6"
            elif name.startswith("TW-argo-"):
                name = "TW-argo"
            elif original_server == "saas.sin.fan":
                name = "电信优选01"
            elif original_server == "144.24.71.172":
                name = "电信优选-02"
            elif original_server == "cloudflare-ip.mofashi.ltd":
                name = "优选IP-14"
            elif original_server == "bestcf.top":
                name = "优选IP-04"
            elif original_server == "cloudflare.182682.xyz":
                name = "优选IP-01"
            else:
                name = f"节点-{index}"
        matched = []
        for override in endpoint_overrides:
            if override["transport"] != "any" and network != override["transport"]:
                continue
            if override["server_regex"] and not re.search(override["server_regex"], original_server, re.IGNORECASE):
                continue
            if override["name_exact"] and match_name not in override["name_exact"]:
                continue
            if override["name_regex"] and not re.search(override["name_regex"], match_name, re.IGNORECASE):
                continue
            matched.append(override)
        variants = []
        expanded = [override for override in matched if override["mode"] == "expand"]
        if expanded:
            for override in expanded:
                for address_index, address in enumerate(override["addresses"], 1):
                    variant = copy.deepcopy(original_proxy)
                    variant["server"] = address
                    suffix = override["name_suffix"]
                    variant["name"] = f"{name}-{suffix}{address_index:02d}" if suffix else f"{name}-{address_index:02d}"
                    variants.append(variant)
        else:
            variant = copy.deepcopy(original_proxy)
            if matched:
                variant["server"] = matched[0]["addresses"][0]
            variant["name"] = name
            variants.append(variant)
        if max_output_nodes and len(proxies) + len(variants) > max_output_nodes:
            raise ValueError(f"expanded node count exceeds the {max_output_nodes} node limit")
        for proxy in variants:
            base_name = str(proxy["name"])
            final_name = base_name
            suffix = 2
            while final_name in used_names:
                final_name = f"{base_name}-{suffix}"
                suffix += 1
            used_names.add(final_name)
            proxy["name"] = final_name
            proxies.append(proxy)
    policy = _rule_policy(source)
    resolved_groups = _resolved_custom_node_groups(proxies, policy)
    entry_groups = {group["name"]: resolved_groups.get(group["name"], {}).get("members", [])
                    for group in policy["custom_node_groups"]}
    expanded = apply_proxy_chains(proxies, source.get("_proxy_chains"), entry_groups, RESERVED_GROUP_NAMES)
    if max_output_nodes and len(expanded) > max_output_nodes:
        raise ValueError(f"proxy chain output exceeds the {max_output_nodes} node limit")
    return expanded


def _clash_proxy(proxy: dict) -> dict:
    """Convert the internal protocol-neutral fields to Clash.Meta names."""
    result = copy.deepcopy(proxy)
    chain_detour = result.pop("_chain_detour", None)
    result.pop("_chain_generated", None)
    result.pop("_chain_internal", None)
    result.pop("_chain_hops", None)
    result.pop("_chain_group", None)
    result.pop("_node_id", None)
    if chain_detour:
        result["dialer-proxy"] = chain_detour
    if result.get("type") == "tuic":
        mappings = {
            "congestion_control": "congestion-controller",
            "udp_relay_mode": "udp-relay-mode",
            "zero_rtt": "zero-rtt",
            "reduce_rtt": "reduce-rtt",
            "fast_open": "fast-open",
            "disable_sni": "disable-sni",
        }
        for source, target in mappings.items():
            if source in result:
                result[target] = result.pop(source)
    if result.get("type") == "anytls":
        if "server_port" in result and "port" not in result:
            result["port"] = result.pop("server_port")
        tls = result.pop("tls", None)
        if isinstance(tls, dict):
            if tls.get("server_name") and "sni" not in result:
                result["sni"] = tls["server_name"]
            if "insecure" in tls and "skip-cert-verify" not in result:
                result["skip-cert-verify"] = bool(tls["insecure"])
            if tls.get("alpn") and "alpn" not in result:
                result["alpn"] = tls["alpn"]
            if isinstance(tls.get("utls"), dict) and tls["utls"].get("fingerprint"):
                result["client-fingerprint"] = tls["utls"]["fingerprint"]
    if result.get("type") == "socks":
        result["type"] = "socks5" if result.get("version", "5") == "5" else "socks4"
        result.pop("version", None)
    if result.get("type") == "wireguard":
        result["type"] = "wireguard"
        result["port"] = result.pop("server_port", result.get("port", 51820))
        result["private-key"] = result.pop("private-key", result.get("private_key", ""))
        result["public-key"] = result.pop("public-key", result.get("public_key", ""))
        result["allowed-ips"] = result.pop("allowed-ips", result.get("allowed_ips", ["0.0.0.0/0", "::/0"]))
    return result


def build(source: dict) -> dict:
    # Keep only the provider's nodes.  The rest of this document is the local
    # policy layer, so a later subscription refresh cannot remove it.
    proxies = normalize_proxies(source)
    policy = _rule_policy(source)
    custom_node_groups = _resolved_custom_node_groups(proxies, policy)
    visible_proxies = [proxy for proxy in proxies if not proxy.get("_chain_internal")]
    result = {
        "mixed-port": 7890,
        "allow-lan": False,
        "mode": "rule",
        "log-level": "info",
        "ipv6": True,
        "unified-delay": True,
        "tcp-concurrent": True,
        "dns": {
            "enable": True,
            "ipv6": True,
            "enhanced-mode": "fake-ip",
            "fake-ip-range": "198.18.0.1/16",
            "respect-rules": True,
            "default-nameserver": ["223.5.5.5", "119.29.29.29"],
            "nameserver": ["https://dns.alidns.com/dns-query", "https://1.1.1.1/dns-query"],
            "proxy-server-nameserver": ["223.5.5.5", "119.29.29.29"],
            "direct-nameserver": ["https://dns.alidns.com/dns-query"],
            "nameserver-policy": {
                "geosite:cn": ["https://dns.alidns.com/dns-query"],
                "geosite:geolocation-!cn": ["https://1.1.1.1/dns-query"],
            },
        },
        "proxies": [_clash_proxy(proxy) for proxy in proxies],
        "proxy-groups": [
            {
                "name": "节点选择",
                "icon": _group_icon("节点选择", policy["icon_set"]),
                "type": "select",
                "proxies": [
                    "自动选择",
                    *[name for name, _ in GROUPS],
                    *custom_node_groups.keys(),
                    *[chain["name"] for chain in normalize_proxy_chains(source.get("_proxy_chains")) if chain["enabled"]],
                    "DIRECT",
                ],
            },
            {
                "name": "自动选择",
                "icon": _group_icon("自动选择", policy["icon_set"]),
                "type": "url-test",
                "include-all": False,
                "proxies": [proxy["name"] for proxy in visible_proxies] + [group["name"] for group in chain_strategy_groups(proxies)],
                "url": "https://www.gstatic.com/generate_204",
                "interval": 300,
                "tolerance": 50,
            },
            {
                "name": FINAL_GROUP,
                "icon": _group_icon(FINAL_GROUP, policy["icon_set"]),
                "type": "select",
                "proxies": ["节点选择", "DIRECT"],
            },
        ],
        "rules": [
            ["GEOSITE", "category-ads-all", "REJECT"],
            ["GEOSITE", "private", "DIRECT"],
            ["GEOIP", "private", "DIRECT", "no-resolve"],
        ],
    }
    result["proxy-groups"].extend(
        {
            "name": name,
            "icon": _group_icon(name, policy["icon_set"]),
            "type": group["mode"],
            **_mihomo_group_options(group["mode"]),
            "proxies": group["members"],
        }
        for name, group in custom_node_groups.items()
    )
    result["proxy-groups"].extend(
        {"name": group["name"], "type": group["health_check"]["mode"],
         "proxies": group["members"], "url": group["health_check"]["url"],
         "interval": group["health_check"]["interval"], "lazy": False,
         **({"tolerance": group["health_check"]["tolerance"]} if group["health_check"]["mode"] == "url-test" else {}),
         **({"strategy": "consistent-hashing"} if group["health_check"]["mode"] == "load-balance" else {})}
        for group in chain_strategy_groups(proxies)
    )
    # FlClash desktop imports only proxies referenced by a proxy group. Chain
    # detours are intentionally hidden from normal choices, but still need a
    # group membership so the importer keeps the intermediate hops.
    chain_internal = [proxy["name"] for proxy in proxies if proxy.get("_chain_internal")]
    if chain_internal:
        result["proxy-groups"].append({
            "name": "__ConfigHarbor链路内部",
            "type": "select",
            "proxies": chain_internal,
            "hidden": True,
        })
    _apply_dns_preset(result["dns"], policy["dns_preset"])
    static_rules = _static_rules(source)
    if static_rules:
        compiled = []
        for rule in static_rules:
            matcher = {"domain": "DOMAIN", "domain_suffix": "DOMAIN-SUFFIX", "ip_cidr": "IP-CIDR"}[rule["type"]]
            parts = [matcher, rule["value"], rule["outbound"]]
            if rule["type"] == "ip_cidr":
                parts.append("no-resolve")
            compiled.append(parts)
        result["rules"][0:0] = compiled
    for rule in _engine_rules(source, "clash"):
        parts = [rule["type"], rule["value"], rule["outbound"]]
        if rule["type"] in {"IP-CIDR", "IP-CIDR6", "GEOIP"}:
            parts.append("no-resolve")
        result["rules"].insert(0, parts)
    providers = _rule_providers(source, "clash")
    if providers:
        result["rule-providers"] = {}
        for provider in providers:
            entry = {
                "type": "http",
                "behavior": provider["behavior"],
                "url": provider["url"],
                "path": f"./ruleset/{provider['name']}.{provider.get('format', 'yaml')}",
                "interval": provider["interval"],
            }
            if provider.get("format"):
                entry["format"] = provider["format"]
            result["rule-providers"][provider["name"]] = entry
            result["rules"].insert(0, ["RULE-SET", provider["name"], provider["outbound"]])
    for name, pattern in GROUPS:
        members = [
            proxy["name"] for proxy in proxies if not proxy.get("_chain_internal") and re.search(pattern, proxy["name"])
        ]
        result["proxy-groups"].append(
            {
                "name": name,
                "icon": _group_icon(name, policy["icon_set"]),
                "type": _rule_group_mode(policy["region_mode"]),
                "proxies": members or ["DIRECT"],
                **_mihomo_group_options(policy["region_mode"]),
            }
        )
    for name, domains, candidates in _ordered_services(policy):
        service_custom_groups = [group for group in policy["service_node_groups"].get(name, []) if group in custom_node_groups]
        mode = "select" if name in DOMESTIC_FINANCE_SERVICE_NAMES else policy["service_mode"]
        first = ["DIRECT"] if name in FINANCE_SERVICE_NAMES and mode == "select" else []
        service_candidates = list(dict.fromkeys([*first, "自动选择", "节点选择", *service_custom_groups, *REGION_NAMES, "DIRECT"]))
        result["proxy-groups"].append(
            {
                "name": name,
                "icon": _group_icon(name, policy["icon_set"]),
                "type": _rule_group_mode(mode),
                "proxies": service_candidates,
                **_mihomo_group_options(mode),
            }
        )
        for domain in domains:
            result["rules"].append(["DOMAIN-SUFFIX", domain, name])
        if name == "Cloudflare":
            result["rules"].extend([f"IP-CIDR{kind}", ip, "Cloudflare", "no-resolve"] for kind, ip in (
                ("", "1.1.1.1/32"), ("", "1.0.0.1/32"),
                ("6", "2606:4700:4700::1111/128"), ("6", "2606:4700:4700::1001/128")))
    result["proxy-groups"].append(
        {
            "name": "cTrader插件算法",
            "icon": _group_icon("cTrader插件算法", policy["icon_set"]),
            "type": _rule_group_mode(policy["region_mode"]),
            "proxies": REGION_CANDIDATES,
            **_mihomo_group_options(policy["region_mode"]),
        }
    )
    result["proxy-groups"].append(
        {
            "name": PEPPERSTONE_MT5_GROUP,
            "icon": _group_icon(PEPPERSTONE_MT5_GROUP, policy["icon_set"]),
            "type": "select",
            "proxies": ["DIRECT", "自动选择", "节点选择", *policy["regions"]],
        }
    )
    for domain in CTRADER_DIRECT_DOMAINS:
        result["rules"].append(["DOMAIN", domain, "DIRECT"])
    for domain in CTRADER_PLUGIN_DOMAINS:
        result["rules"].append(["DOMAIN", domain, "cTrader插件算法"])
    for domain in PEPPERSTONE_MT5_DOMAINS:
        result["rules"].append(["DOMAIN", domain, PEPPERSTONE_MT5_GROUP])
    result["rules"].extend(
        [
            ["GEOSITE", "cn", "DIRECT"],
            ["GEOIP", "CN", "DIRECT"],
            ["GEOSITE", "geolocation-!cn", "节点选择"],
            ["MATCH", FINAL_GROUP],
        ]
    )
    # mihomo's rules field is a list of comma-delimited strings.  YAML lists
    # (for example `- - DOMAIN - ...`) parse fine in Python but are rejected
    # by the Clash.Meta Go decoder as "cannot unmarshal !!seq into string".
    result["rules"] = [",".join(str(part) for part in rule) for rule in result["rules"]]
    return _apply_clash_rule_policy(result, policy)


def build_stash(source: dict) -> dict:
    """Build a bounded Stash configuration from the shared policy model."""
    policy = _rule_policy(source)
    if policy["stash_dns_preset"] == "default" and policy["dns_preset"] != "current":
        raise ValueError("Stash output currently supports only the current DNS preset")
    common = {"name", "type", "server", "port", "udp", "dialer-proxy"}
    allowed = {
        "ss": common | {"cipher", "password", "plugin", "plugin-opts", "skip-cert-verify"},
        "vless": common | {"uuid", "tls", "servername", "client-fingerprint", "skip-cert-verify", "alpn", "encryption", "flow", "reality-opts", "network", "ws-opts", "grpc-opts", "http-opts", "h2-opts", "xhttp-opts", "packet-encoding"},
        "trojan": common | {"password", "sni", "skip-cert-verify", "alpn", "network", "ws-opts", "grpc-opts"},
        "hysteria2": common | {"password", "sni", "skip-cert-verify", "alpn", "obfs", "obfs-password", "tfo"},
        "vmess": common | {"uuid", "alterId", "cipher", "tls", "servername", "skip-cert-verify", "alpn", "network", "ws-opts", "grpc-opts", "http-opts", "h2-opts", "packet-encoding", "reality-opts"},
        "http": common | {"username", "password", "tls", "servername", "sni", "skip-cert-verify", "headers"},
        "socks5": common | {"username", "password", "tls", "sni", "skip-cert-verify"},
        "anytls": common | {"password", "sni", "skip-cert-verify", "alpn"},
        "tuic": common | {"uuid", "password", "sni", "skip-cert-verify", "alpn", "congestion-controller", "udp-relay-mode", "version"},
        "trusttunnel": common | {"username", "password", "trusttunnel", "sni", "skip-cert-verify", "alpn"},
        "hysteria": common | {"tls", "auth-str", "obfs", "protocol", "up", "down", "sni", "alpn", "skip-cert-verify"},
        "wireguard": common | {"private-key", "public-key", "ip", "ipv6", "allowed-ips", "pre-shared-key", "mtu", "persistent-keepalive", "reserved", "dns"},
        "ssr": common | {"cipher", "password", "obfs", "protocol", "obfs-param", "protocol-param"},
        "snell": common | {"psk", "version", "obfs-opts", "reuse", "mode", "userkey"},
        "juicity": common | {"uuid", "password", "sni", "skip-cert-verify", "alpn"},
        "mieru": common | {"username", "password", "transport", "port-range", "multiplexing", "handshake-mode", "traffic-pattern"},
        "masque": common | {"private-key", "public-key", "ip", "ipv6", "dns", "network", "sni", "connect-uri", "mtu", "keepalive"},
        "ssh": common | {"user", "password", "private-key", "private-key-passphrase", "host-key", "host-key-algorithms"},
        "tailscale": {"name", "type", "auth-key", "hostname", "control-url", "exit-node", "auto-route-disabled", "direct-peer-udp", "dialer-proxy"},
    }
    stash_ciphers = {"aes-128-gcm", "aes-192-gcm", "aes-256-gcm", "aes-128-cfb", "aes-192-cfb", "aes-256-cfb", "aes-128-ctr", "aes-192-ctr", "aes-256-ctr", "rc4-md5", "chacha20", "chacha20-ietf", "xchacha20", "chacha20-ietf-poly1305", "xchacha20-ietf-poly1305", "2022-blake3-aes-128-gcm", "2022-blake3-aes-256-gcm"}
    for proxy in normalize_proxies(source):
        if proxy.get("type") == "anytls" and isinstance(proxy.get("tls"), dict):
            tls = proxy["tls"]
            if set(tls) - {"enabled", "server_name", "insecure", "alpn", "utls"} or (isinstance(tls.get("utls"), dict) and set(tls["utls"]) - {"enabled", "fingerprint"}):
                raise ValueError("Stash AnyTLS node has unsupported TLS options")
        item = _clash_proxy(proxy)
        kind = item.get("type")
        if kind not in allowed:
            raise ValueError(f"Stash output does not support protocol: {kind}")
        extra = set(item) - allowed[kind]
        if extra:
            raise ValueError(f"Stash {kind} node has unsupported fields: {', '.join(sorted(extra))}")
        if kind != "tailscale" and (not item.get("server") or not item.get("port")):
            raise ValueError(f"Stash {kind} node requires a server and port")
        if kind == "ss" and (item.get("cipher") not in stash_ciphers or not item.get("password")):
            raise ValueError("Stash Shadowsocks node requires a supported cipher and password")
        if kind == "ss" and (item.get("plugin") or item.get("plugin-opts")):
            opts = item.get("plugin-opts")
            if item.get("plugin") != "obfs" or not isinstance(opts, dict) or set(opts) - {"mode", "host"} or opts.get("mode") not in {"http", "tls"}:
                raise ValueError("Stash Shadowsocks output supports only the obfs plugin with http or tls mode")
        if kind in {"trojan", "hysteria2"} and not item.get("password"):
            raise ValueError(f"Stash {kind} node requires a password")
        if kind == "trojan" and item.get("network", "tcp") not in {"tcp", "ws", "grpc", ""}:
            raise ValueError("Stash Trojan output supports TCP, WebSocket and gRPC only")
        if kind == "hysteria2" and item.get("obfs") not in {None, "", "salamander", "gecko"}:
            raise ValueError("Stash Hysteria2 obfuscation must be salamander or gecko")
        if kind in {"vmess", "tuic", "juicity"} and not item.get("uuid"):
            raise ValueError(f"Stash {kind} node requires a UUID")
        if kind in {"anytls", "tuic", "trusttunnel", "ssr", "juicity", "mieru"} and not item.get("password"):
            raise ValueError(f"Stash {kind} node requires a password")
        if kind == "snell" and (not item.get("psk") or item.get("version", 1) not in {1, 2, 3, 4, 5, 6}):
            raise ValueError("Stash Snell requires a PSK and supported version")
        if kind == "masque" and (not item.get("private-key") or not item.get("public-key") or not (item.get("ip") or item.get("ipv6"))):
            raise ValueError("Stash MASQUE requires keys and a tunnel address")
        if kind == "mieru" and (not item.get("username") or item.get("transport") not in {"tcp", "udp"}):
            raise ValueError("Stash Mieru requires a username and TCP or UDP transport")
        if kind == "vmess" and (item.get("network", "tcp") not in {"tcp", "ws", "grpc", "http", "h2", ""} or item.get("cipher", "auto") not in {"auto", "aes-128-gcm", "chacha20-poly1305", "none"}):
            raise ValueError("Stash VMess transport or cipher is unsupported")
        if kind == "tuic" and (item.get("udp-relay-mode", "native") not in {"native", ""} or item.get("version", 5) != 5 or item.get("congestion-controller", "") not in {"", "bbr", "cubic", "new-reno"}):
            raise ValueError("Stash TUIC output supports v5 with native UDP and documented congestion control only")
        if kind == "trusttunnel":
            opts = item.get("trusttunnel") or {}
            if not isinstance(opts, dict) or set(opts) - {"transport", "client_random", "anti_dpi"} or opts.get("transport", "http2") not in {"http2", "http3"} or opts.get("client_random") or opts.get("anti_dpi"):
                raise ValueError("Stash TrustTunnel output does not support these transport options")
        if kind == "wireguard":
            if not all(item.get(key) for key in ("ip", "private-key", "public-key")):
                raise ValueError("Stash WireGuard requires an IPv4 address and keys")
            if set(item.get("allowed-ips", [])) != {"0.0.0.0/0", "::/0"}:
                raise ValueError("Stash WireGuard output does not support custom allowed-ips")
        if kind == "vless":
            encryption = item.get("encryption", "none")
            if not item.get("uuid") or not isinstance(encryption, str) or (encryption != "none" and not encryption.startswith("mlkem768x25519plus.")):
                raise ValueError("Stash VLESS output requires a UUID and supported encryption")
            if item.get("network", "tcp") not in {"tcp", "ws", "grpc", "http", "h2", "xhttp", ""}:
                raise ValueError("Stash VLESS transport is unsupported")
            if item.get("packet-encoding") not in {None, "", "xudp", "packetaddr", "none"}:
                raise ValueError("Stash VLESS node has unsupported packet encoding")
        for field, keys in (("ws-opts", {"path", "headers", "max-early-data", "early-data-header-name"}), ("grpc-opts", {"grpc-service-name"}), ("http-opts", {"method", "path", "headers"}), ("h2-opts", {"host", "path"}), ("xhttp-opts", {"host", "path", "mode", "headers"}), ("reality-opts", {"public-key", "short-id"})):
            if field in item and (not isinstance(item[field], dict) or set(item[field]) - keys):
                raise ValueError(f"Stash {kind} node has unsupported {field}")
    for provider in _rule_providers(source, "clash"):
        if provider.get("format") == "mrs" and provider.get("behavior") not in {"domain", "ipcidr"}:
            raise ValueError("Stash MRS rule providers require domain or ipcidr behavior")
    clash = build(source)
    for group in clash["proxy-groups"]:
        icon = group.get("icon")
        if icon:
            parsed = urllib.parse.urlsplit(icon)
            if parsed.scheme != "https" or not parsed.netloc or not parsed.path.lower().endswith((".png", ".jpg", ".jpeg")):
                group.pop("icon", None)
    for proxy in clash["proxies"]:
        if proxy.get("type") == "vless":
            if "servername" in proxy:
                proxy["sni"] = proxy.pop("servername")
            if proxy.get("encryption") == "none":
                proxy.pop("encryption")
        elif proxy.get("type") == "hysteria2":
            proxy["auth"] = proxy.pop("password")
            if "tfo" in proxy:
                proxy["fast-open"] = proxy.pop("tfo")
        elif proxy.get("type") == "tuic":
            proxy.pop("udp-relay-mode", None)
            if not proxy.get("congestion-controller"):
                proxy.pop("congestion-controller", None)
            if not proxy.get("alpn"):
                proxy.pop("alpn", None)
            proxy["version"] = 5
        elif proxy.get("type") == "trusttunnel":
            options = proxy.pop("trusttunnel", {}) or {}
            proxy["quic"] = options.get("transport", "http2") == "http3"
        elif proxy.get("type") == "hysteria":
            proxy.pop("tls", None)
            for old, new in (("up", "up-speed"), ("down", "down-speed")):
                if old in proxy:
                    try:
                        proxy[new] = int(proxy.pop(old))
                    except (TypeError, ValueError) as exc:
                        raise ValueError("Stash Hysteria bandwidth must be an integer in Mbps") from exc
        elif proxy.get("type") == "wireguard":
            proxy.pop("allowed-ips", None)
            for old, new in (("pre-shared-key", "preshared-key"), ("persistent-keepalive", "keepalive")):
                if old in proxy:
                    proxy[new] = proxy.pop(old)
        elif proxy.get("type") == "http" and "servername" in proxy:
            proxy["sni"] = proxy.pop("servername")
    dns = clash["dns"]
    result = {
        "mode": "rule", "log-level": "info",
        "dns": {"default-nameserver": dns["default-nameserver"],
                "nameserver": dns["nameserver"],
                "nameserver-policy": dns["nameserver-policy"]},
        "proxies": clash["proxies"], "proxy-groups": clash["proxy-groups"],
        **({"rule-providers": clash["rule-providers"]} if "rule-providers" in clash else {}),
        "rules": clash["rules"],
    }
    if policy["stash_dns_preset"] == "split":
        result["dns"] = {
            "follow-rule": True,
            "default-nameserver": ["223.5.5.5", "119.29.29.29"],
            "proxy-server-nameserver": ["223.5.5.5", "119.29.29.29"],
            "nameserver": ["https://1.1.1.1/dns-query"],
            "nameserver-policy": {"geosite:cn": ["223.5.5.5", "119.29.29.29"]},
        }
        result["rules"][0:0] = [
            "IP-CIDR,1.1.1.1/32,自动选择,no-resolve",
            "IP-CIDR,223.5.5.5/32,DIRECT,no-resolve",
            "IP-CIDR,119.29.29.29/32,DIRECT,no-resolve",
        ]
    return result


LOON_SUPPORTED_PROTOCOLS = {"ss", "ssr", "vmess", "vless", "trojan", "http", "socks5", "hysteria2", "anytls", "snell", "wireguard"}


def _loon_quote(value: object) -> str:
    """Quote a Loon value when its delimiters would otherwise change parsing."""
    text = str(value)
    if any(ord(char) < 32 or char in '\\"' for char in text):
        raise ValueError("Loon value contains unsupported control, quote, or backslash characters")
    if any(char in text for char in ",=") or text != text.strip():
        return '"' + text + '"'
    return text


def _loon_option(key: str, value: object) -> str:
    return f"{key}={_loon_quote(value)}"


def _loon_bool(value: object) -> str:
    return "true" if bool(value) else "false"


def _loon_node(proxy: dict) -> str:
    """Render the shared node model with Loon's current native syntax."""
    if proxy.get("type") == "anytls" and isinstance(proxy.get("tls"), dict):
        tls = proxy["tls"]
        if set(tls) - {"enabled", "server_name", "insecure", "alpn", "utls", "reality"} or tls.get("enabled", True) is not True:
            raise ValueError("Loon AnyTLS has unsupported TLS options")
        for nested, flat in (("server_name", "sni"), ("insecure", "skip-cert-verify"), ("alpn", "alpn")):
            if nested in tls and flat in proxy and tls[nested] != proxy[flat]:
                raise ValueError(f"Loon AnyTLS has conflicting {flat}")
        utls = tls.get("utls", {})
        if not isinstance(utls, dict) or set(utls) - {"enabled", "fingerprint"} or (utls.get("enabled") is False and utls.get("fingerprint")):
            raise ValueError("Loon AnyTLS has unsupported uTLS options")
        if "enabled" in utls and type(utls["enabled"]) is not bool:
            raise ValueError("Loon AnyTLS uTLS enabled must be a boolean")
        reality = tls.get("reality")
        if reality is not None:
            if not isinstance(reality, dict) or set(reality) - {"enabled", "public_key", "short_id"} or type(reality.get("enabled", False)) is not bool:
                raise ValueError("Loon AnyTLS has unsupported Reality options")
            if reality.get("enabled", False):
                proxy = copy.deepcopy(proxy)
                mapped = {"public-key": reality.get("public_key"), "short-id": reality.get("short_id", "")}
                if proxy.get("reality-opts") and proxy["reality-opts"] != mapped:
                    raise ValueError("Loon AnyTLS has conflicting Reality options")
                proxy["reality-opts"] = mapped
            elif reality.get("public_key") or reality.get("short_id"):
                raise ValueError("Loon AnyTLS has disabled Reality with keys")
    item = _clash_proxy(proxy)
    if item.get("type") == "wireguard" and "peers" in proxy:
        for key in ("public-key", "allowed-ips"):
            if key not in proxy and key.replace("-", "_") not in proxy:
                item.pop(key, None)
    if item.get("client-fingerprint") == "":
        item.pop("client-fingerprint", None)
    return loon_native.render_node(item)


def _loon_native_rule(rule: dict, condition: bool = False) -> str:
    kind = rule["type"]
    if kind in {"AND", "OR", "NOT"}:
        expression = kind + ",(" + ",".join("(" + _loon_native_rule(child, True) + ")" for child in rule["conditions"]) + ")"
    else:
        expression = kind + "," + rule["value"]
    if not condition:
        expression += "," + rule["outbound"]
    if rule.get("no_resolve"):
        expression += ",no-resolve"
    return expression


def _loon_rule(kind: str, value: str, outbound: str, no_resolve: bool = False) -> str:
    if kind == "FINAL":
        return f"FINAL,{_loon_quote(outbound)}"
    parts = [kind, value, outbound]
    if no_resolve:
        parts.append("no-resolve")
    return ",".join(_loon_quote(part) for part in parts)


def loon_chain_plan(source: dict, proxies: list[dict] | None = None) -> dict:
    """Materialize native chains without emitting Clash detour node copies."""
    policy = _rule_policy(source)
    if proxies is None:
        proxies = normalize_proxies({**source, "_proxy_chains": []})
    groups = _resolved_custom_node_groups(proxies, policy)
    definitions = normalize_proxy_chains(source.get("_proxy_chains"))
    enabled = [chain for chain in definitions if chain["enabled"]]
    for chain in enabled:
        name = loon_native.atom(chain["name"], "proxy chain name")
        if name.startswith(("#", ";", "[")) or name.casefold() in {"proxy", "direct", "reject"}:
            raise ValueError("Loon proxy chain name is reserved")
        health = chain.get("health_check")
        if health:
            if health["mode"] == "load-balance":
                raise ValueError("Loon whole-chain consistent-hashing load-balance is not equivalent; use url-test or fallback")
            loon_native.url(health["url"], "chain check URL", ("http", "https"))
    # Reuse shared stable references, overlap, cycle, transport and size guards.
    expanded = apply_proxy_chains(proxies, definitions, {name: group["members"] for name, group in groups.items()}, RESERVED_GROUP_NAMES)
    if source.get("_max_normalized_nodes") and len(expanded) > int(source["_max_normalized_nodes"]):
        raise ValueError("Loon proxy chain output exceeds the configured node limit")
    descriptors = chain_strategy_groups(expanded)
    paths = []
    by_name = {proxy["name"]: proxy for proxy in proxies}
    udp_by_chain = {chain["name"]: chain.get("udp") for chain in enabled}
    metadata = []
    for proxy in expanded:
        if not proxy.get("_chain_generated") or (proxy.get("_chain_internal") and not proxy.get("_chain_group")):
            continue
        hops = proxy["_chain_hops"]
        owner = proxy.get("_chain_group", {}).get("name", proxy["name"])
        concrete = [by_name[member] for hop in hops for member in groups.get(hop, {}).get("members", [hop])]
        supports_udp = all(p.get("udp", False) is True and p.get("type") not in {"http", "socks4"}
                           and not (p.get("type") == "socks" and str(p.get("version", "5")) != "5") for p in concrete)
        requested = udp_by_chain[owner]
        if requested is True and not supports_udp:
            raise ValueError("Loon proxy chain UDP requires UDP-capable nodes in every hop and entry group")
        paths.append({"name": proxy["name"], "hops": hops, "udp": supports_udp if requested is None else requested})
        if not proxy.get("_chain_group"):
            metadata.append({"name": owner, "hops": hops, "path_count": 1, "runtime_status": "not_observed"})
    for descriptor in descriptors:
        metadata.append({"name": descriptor["name"], "hops": descriptor["hops"], "health_check": descriptor["health_check"],
                         "path_count": len(descriptor["members"]), "runtime_status": "not_observed"})
    # The editor must not turn a name into section syntax or option parameters.
    for path in paths:
        for name in [path["name"], *path["hops"]]:
            loon_native.atom(name, "proxy chain hop")
            if name.startswith(("#", ";", "[")):
                raise ValueError("Loon proxy chain hop starts with a comment or section marker")
    return {"paths": paths, "groups": descriptors, "metadata": metadata, "names": [chain["name"] for chain in enabled]}


def build_loon(source: dict) -> str:
    """Build a standalone Loon INI profile from the shared policy model."""
    policy = _rule_policy(source)
    settings = policy["loon_settings"]
    if policy["include_ads"]:
        raise ValueError("Loon output cannot translate Clash GEOSITE ad rules; disable advertising rules in a custom preset")
    if policy["dns_preset"] != "current":
        raise ValueError("Loon output does not support the selected Clash DNS preset")
    if policy["include_geo"]:
        raise ValueError("Loon output cannot translate the complete Clash GEOSITE geographic policy; disable geographic rules in a custom preset")
    if _engine_rules(source, "singbox") or _has_engine_rule_providers(source):
        raise ValueError("Loon output does not support sing-box-specific rules or rule providers")
    proxies = normalize_proxies({**source, "_proxy_chains": []})
    chains = loon_chain_plan(source, proxies)
    visible = [proxy for proxy in proxies if not proxy.get("_chain_internal")]
    if not visible:
        raise ValueError("subscription returned no Loon-compatible proxies")
    node_lines = [_loon_node(proxy) for proxy in visible]
    node_names = [str(proxy["name"]) for proxy in visible]
    if any(name != name.strip() or name.startswith(("#", ";", "[")) or name.casefold() in {reserved.casefold() for reserved in RESERVED_GROUP_NAMES} or any(ord(char) < 32 or char in ',=\\"' for char in name) for name in node_names):
        raise ValueError("Loon node name conflicts with a policy name or contains a delimiter")
    groups = _resolved_custom_node_groups(visible, policy)
    if any(name.startswith(("#", ";", "[")) or any(ord(char) < 32 or char in ',=\\"' for char in name) for name in groups):
        raise ValueError("Loon custom group name contains a delimiter")
    known = {"DIRECT", "REJECT", "节点选择", "自动选择", FINAL_GROUP, *policy["regions"], *policy["services"], *groups, *node_names, *chains["names"]}
    if policy["include_c_trader"]:
        known.add("cTrader插件算法")
    if policy["include_mt5"]:
        known.add(PEPPERSTONE_MT5_GROUP)
    for rule in [*_static_rules(source), *_engine_rules(source, "clash"), *policy["loon_rules"], *policy["loon_rule_sets"]]:
        if rule["outbound"] not in known:
            raise ValueError("Loon rule references a disabled or missing policy")
    for plugin in policy["loon_plugins"]:
        if plugin.get("outbound") and plugin["outbound"] not in known:
            raise ValueError("Loon plugin references a disabled or missing policy")
    if _rule_providers(source):
        raise ValueError("Loon output cannot assume Clash or sing-box providers use Loon rule syntax")
    general = {"dns-server": policy["loon_dns_servers"], "proxy-test-url": "https://www.gstatic.com/generate_204",
               "test-timeout": 5, "allow-udp-proxy": True, **settings["general"]}
    lines = ["# ConfigHarbor generated Loon profile", "", "[General]"]
    lines.extend(key + " = " + (",".join(value) if isinstance(value, list) else loon_native.literal(value))
                 for key, value in general.items())
    lines.extend(["", "[Proxy]", *node_lines, "", "[Proxy Group]"])
    def group(name: str, mode: str, members: list[str], options: list[str] | None = None) -> None:
        if mode != "select":
            options = ["url = " + general["proxy-test-url"], "interval = " + str(settings["group_interval"])]
            if mode == "url-test":
                options.append("tolerance = " + str(settings["group_tolerance"]))
            elif mode == "load-balance":
                options.append("algorithm = " + settings["group_algorithm"])
        values = [name, " = ", mode]
        values.extend("," + _loon_quote(member) for member in (members or ["DIRECT"]))
        if options:
            values.extend("," + option for option in options)
        icon = _group_icon(name, policy["icon_set"])
        if icon.startswith("https://"):
            values.append(",img-url=" + _loon_quote(icon))
        lines.append("".join(values))
    group("节点选择", "select", ["自动选择", *[name for name in REGION_NAMES if name in policy["regions"]], *groups.keys(), *chains["names"], *node_names, "DIRECT"])
    group("自动选择", "url-test", node_names, ["url = https://www.gstatic.com/generate_204", "interval = 300"])
    group(FINAL_GROUP, "select", ["节点选择", "DIRECT"])
    for descriptor in chains["groups"]:
        health = descriptor["health_check"]
        values = [health["mode"], *descriptor["members"],
                  "url = " + health["url"], "interval = " + str(health["interval"])]
        if health["mode"] == "url-test":
            values.append("tolerance = " + str(health["tolerance"]))
        lines.append(descriptor["name"] + " = " + ",".join(values))
    for name, item in groups.items():
        options = [] if item["mode"] == "select" else ["url = https://www.gstatic.com/generate_204", "interval = 300"]
        group(name, item["mode"], item["members"], options)
    for name, pattern in GROUPS:
        if name not in policy["regions"]:
            continue
        members = [proxy["name"] for proxy in visible if re.search(pattern, str(proxy.get("name", "")))]
        group(name, policy["region_mode"] if members else "select", members, [] if policy["region_mode"] == "select" or not members else ["url = https://www.gstatic.com/generate_204", "interval = 300"])
    for name, domains, candidates in SERVICES:
        if name not in policy["services"]:
            continue
        service_candidates = ["自动选择", "节点选择", *[group for group in policy["service_node_groups"].get(name, []) if group in groups], *[region for region in REGION_NAMES if region in policy["regions"]], "DIRECT"]
        if policy["service_mode"] != "select":
            # Loon checks concrete nodes. Do not pass DIRECT or nested selectors
            # to automatic groups, where they may bypass or evade health checks.
            service_candidates = list(dict.fromkeys(
                [member for custom in policy["service_node_groups"].get(name, []) if custom in groups
                 for member in groups[custom]["members"]] + node_names))
        group(name, policy["service_mode"], service_candidates, [] if policy["service_mode"] == "select" else ["url = https://www.gstatic.com/generate_204", "interval = 300"])
    if policy["include_c_trader"]:
        group("cTrader插件算法", policy["region_mode"], ["节点选择", *policy["regions"], "DIRECT"] if policy["region_mode"] == "select" else node_names)
    if policy["include_mt5"]:
        group(PEPPERSTONE_MT5_GROUP, "select", ["DIRECT", "自动选择", "节点选择", *policy["regions"]])
    if chains["paths"]:
        lines.extend(["", "[Proxy Chain]"])
        lines.extend(path["name"] + " = " + ",".join([*path["hops"], "udp=" + _loon_bool(path["udp"])]) for path in chains["paths"])
    lines.extend(["", "[Rule]"])
    for rule in policy["loon_rules"]:
        lines.append(_loon_native_rule(rule))
    for rule in reversed(_engine_rules(source, "clash")):
        kind = rule["type"]
        if kind == "GEOSITE":
            raise ValueError("Loon output cannot translate Clash GEOSITE rules")
        if kind not in {"DOMAIN", "DOMAIN-SUFFIX", "DOMAIN-KEYWORD", "IP-CIDR", "IP-CIDR6", "GEOIP"}:
            raise ValueError(f"Loon output does not support Clash rule type: {kind}")
        if kind == "GEOIP" and not re.fullmatch(r"[A-Za-z]{2}", rule["value"]):
            raise ValueError("Loon GEOIP requires a two-letter country code")
        lines.append(_loon_rule(kind, rule["value"].upper() if kind == "GEOIP" else rule["value"], rule["outbound"], kind in {"IP-CIDR", "IP-CIDR6", "GEOIP"}))
    for rule in _static_rules(source):
        kind = {"domain": "DOMAIN", "domain_suffix": "DOMAIN-SUFFIX", "ip_cidr": "IP-CIDR6" if ":" in rule["value"] else "IP-CIDR"}[rule["type"]]
        lines.append(_loon_rule(kind, rule["value"], rule["outbound"], rule["type"] == "ip_cidr"))
    for name, domains, _ in SERVICES:
        if name in policy["services"]:
            lines.extend(_loon_rule("DOMAIN-SUFFIX", domain, name) for domain in domains)
    if policy["include_c_trader"]:
        lines.extend(_loon_rule("DOMAIN", domain, "DIRECT") for domain in CTRADER_DIRECT_DOMAINS)
        lines.extend(_loon_rule("DOMAIN", domain, "cTrader插件算法") for domain in CTRADER_PLUGIN_DOMAINS)
    if policy["include_mt5"]:
        lines.extend(_loon_rule("DOMAIN", domain, PEPPERSTONE_MT5_GROUP) for domain in PEPPERSTONE_MT5_DOMAINS)
    if policy["loon_geo_preset"] == "cn_ip":
        lines.append(_loon_rule("GEOIP", "CN", "DIRECT", True))
    lines.append(_loon_rule("FINAL", "", FINAL_GROUP))
    if policy["loon_rule_sets"]:
        lines.extend(["", "[Remote Rule]"])
        for entry in policy["loon_rule_sets"]:
            parts = [entry["url"], f"policy={entry['outbound']}"]
            if entry["tag"]:
                parts.append(f"tag={entry['tag']}")
            parts.append(f"enabled={_loon_bool(entry['enabled'])}")
            lines.append(", ".join(parts))
    if policy["loon_rewrites"] or settings["rewrite_local"]:
        lines.extend(["", "[Rewrite]"])
        lines.extend(f"{entry['pattern']} {entry['status']} {entry['replacement']}" for entry in policy["loon_rewrites"])
        lines.extend(settings["rewrite_local"])
    if policy["loon_plugins"]:
        lines.extend(["", "[Plugin]"])
        for entry in policy["loon_plugins"]:
            parts = [entry["url"]]
            if entry["tag"]:
                parts.append(f"tag={entry['tag']}")
            if entry.get("outbound"):
                parts.append(f"policy={entry['outbound']}")
            if entry.get("img_url"):
                parts.append(f"img-url={entry['img_url']}")
            parts.append(f"enabled={_loon_bool(entry['enabled'])}")
            lines.append(", ".join(parts))
    lines.extend(loon_native.render_settings(settings))
    return "\n".join(lines) + "\n"


def _quantumult_x_node(proxy: dict, compatibility_warnings: list | None = None) -> str:
    item = _clash_proxy(proxy)
    if item.get("client-fingerprint") == "":
        item.pop("client-fingerprint", None)
    compatibility = compatibility_warnings is not None
    if compatibility and item.get("client-fingerprint"):
        compatibility_warnings.append("Quantumult X 使用客户端自身的 TLS 指纹，无法保留源节点指定的指纹。")
        item.pop("client-fingerprint")
    kind = item.get("type")
    common = {"name", "type", "server", "port", "udp"}
    allowed = {
        "ss": common | {"cipher", "password", "plugin", "plugin-opts"},
        "trojan": common | {"password", "sni", "skip-cert-verify"},
        "vmess": common | {"uuid", "cipher", "alterId", "tls", "servername", "skip-cert-verify"},
        "vless": common | {"uuid", "tls", "servername", "skip-cert-verify", "network", "ws-opts", "encryption"} | ({"reality-opts", "flow", "alpn"} if compatibility else set()),
    }
    if compatibility:
        allowed.update({
            "ssr": common | {"cipher", "password", "protocol", "protocol-param", "obfs", "obfs-param"},
            "http": common | {"username", "password", "tls", "servername", "sni", "skip-cert-verify"},
            "socks5": common | {"username", "password", "tls", "servername", "sni", "skip-cert-verify"},
            "anytls": common | {"password", "sni", "skip-cert-verify"},
        })
    if kind not in allowed:
        raise ValueError(f"Quantumult X output does not support protocol: {kind or 'unknown'}")
    extra = set(item) - allowed[kind]
    if extra:
        raise ValueError(f"Quantumult X {kind} node has unsupported fields: {', '.join(sorted(extra))}")
    def value(field: str, raw: object) -> str:
        text = str(raw)
        if not text or text != text.strip() or any(ord(c) < 32 or c == ',' for c in text):
            raise ValueError(f"Quantumult X invalid {field}")
        return text
    server = value("server", item.get("server", ""))
    port = item.get("port")
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError("Quantumult X invalid port")
    if ":" in server and not server.startswith("["):
        server = f"[{server}]"
    name = value("node name", item.get("name", ""))
    fields = []
    if kind == "ss":
        fields.extend(["method=" + value("cipher", item.get("cipher", "")), "password=" + value("password", item.get("password", ""))])
        plugin = item.get("plugin")
        opts = item.get("plugin-opts")
        if plugin is not None or opts is not None:
            if plugin != "obfs" or not isinstance(opts, dict):
                raise ValueError("Quantumult X Shadowsocks supports only the simple-obfs plugin")
            if set(opts) - {"mode", "host", "uri"} or opts.get("mode") not in {"http", "tls"}:
                raise ValueError("Quantumult X simple-obfs requires http or tls mode and supports only host and uri options")
            fields.append("obfs=" + opts["mode"])
            for key, option in (("host", "obfs-host"), ("uri", "obfs-uri")):
                if key in opts:
                    if not isinstance(opts[key], str):
                        raise ValueError(f"Quantumult X invalid {option}")
                    fields.append(option + "=" + value(option, opts[key]))
    elif kind == "ssr":
        fields.extend(["method=" + value("cipher", item.get("cipher", "")),
                       "password=" + value("password", item.get("password", "")),
                       "ssr-protocol=" + value("SSR protocol", item.get("protocol", ""))])
        for key, output in (("protocol-param", "ssr-protocol-param"), ("obfs", "obfs"), ("obfs-param", "obfs-host")):
            if item.get(key):
                fields.append(output + "=" + value(key, item[key]))
    elif kind in {"http", "socks5", "anytls"}:
        if kind == "anytls":
            fields.append("password=" + value("password", item.get("password", "")))
        else:
            for key in ("username", "password"):
                if item.get(key):
                    fields.append(key + "=" + value(key, item[key]))
        tls = True if kind == "anytls" else item.get("tls", False)
        if type(tls) is not bool:
            raise ValueError("Quantumult X TLS must be a boolean")
        sni = item.get("sni") or item.get("servername")
        if item.get("sni") and item.get("servername") and item["sni"] != item["servername"]:
            raise ValueError("Quantumult X TLS server names conflict")
        if tls:
            fields.append("over-tls=true")
            if sni:
                fields.append("tls-host=" + value("SNI", sni))
            fields.append("tls-verification=" + _loon_bool(not item.get("skip-cert-verify", False)))
        elif sni or item.get("skip-cert-verify"):
            raise ValueError("Quantumult X TLS options require TLS")
    elif kind == "trojan":
        fields.extend(["password=" + value("password", item.get("password", "")), "over-tls=true"])
        if item.get("sni"):
            fields.append("tls-host=" + value("SNI", item["sni"]))
        fields.append("tls-verification=" + _loon_bool(not item.get("skip-cert-verify", False)))
    elif kind == "vless":
        if item.get("encryption", "none") not in ("", "none"):
            raise ValueError("Quantumult X VLESS supports only no encryption")
        network = item.get("network") or "tcp"
        if network not in {"tcp", "ws"}:
            raise ValueError("Quantumult X VLESS supports only TCP and WebSocket")
        fields.extend(["method=none", "password=" + value("UUID", item.get("uuid", ""))])
        tls = item.get("tls", False)
        if type(tls) is not bool:
            raise ValueError("Quantumult X VLESS TLS must be a boolean")
        if network == "ws":
            opts = item.get("ws-opts") or {}
            if not isinstance(opts, dict) or set(opts) - {"path", "headers"}:
                raise ValueError("Quantumult X VLESS WebSocket options are unsupported")
            headers = opts.get("headers") or {}
            if not isinstance(headers, dict) or any(k.lower() != "host" for k in headers) or len(headers) > 1:
                raise ValueError("Quantumult X VLESS WebSocket headers are unsupported")
            host = next(iter(headers.values()), "")
            if not compatibility and host and item.get("servername") and host.lower() != item["servername"].lower():
                raise ValueError("Quantumult X VLESS cannot preserve different WebSocket Host and TLS server name")
            fields.append("obfs=" + ("wss" if tls else "ws"))
            if opts.get("path"):
                fields.append("obfs-uri=" + value("WebSocket path", opts["path"]))
            if host or item.get("servername"):
                fields.append("obfs-host=" + value("WebSocket host", host or item["servername"]))
        else:
            if item.get("ws-opts"):
                raise ValueError("Quantumult X VLESS WebSocket options require WebSocket")
            if tls:
                fields.append("obfs=over-tls")
                if item.get("servername"):
                    fields.append("obfs-host=" + value("server name", item["servername"]))
            elif item.get("servername") or item.get("skip-cert-verify"):
                raise ValueError("Quantumult X VLESS TLS options require TLS")
        if tls:
            fields.append("tls-verification=" + _loon_bool(not item.get("skip-cert-verify", False)))
            if compatibility and item.get("servername"):
                fields.append("tls-host=" + value("TLS server name", item["servername"]))
        if compatibility:
            reality = item.get("reality-opts")
            flow = item.get("flow")
            if reality is not None:
                if not tls or not isinstance(reality, dict) or set(reality) - {"public-key", "short-id"} or not reality.get("public-key"):
                    raise ValueError("Quantumult X VLESS Reality requires TLS and a public key")
                fields.append("reality-base64-pubkey=" + value("Reality public key", reality["public-key"]))
                if reality.get("short-id"):
                    fields.append("reality-hex-shortid=" + value("Reality short ID", reality["short-id"]))
            if flow:
                if flow != "xtls-rprx-vision" or network != "tcp" or not tls:
                    raise ValueError("Quantumult X VLESS flow is unsupported")
                fields.append("vless-flow=" + flow)
            if item.get("alpn"):
                if reality:
                    compatibility_warnings.append("Quantumult X Reality 使用客户端默认 ALPN，源节点 ALPN 不会生效。")
                else:
                    protocols = item["alpn"]
                    if not isinstance(protocols, list) or not all(isinstance(p, str) and 0 < len(p.encode("utf-8")) <= 255 for p in protocols):
                        raise ValueError("Quantumult X VLESS ALPN is invalid")
                    fields.append("tls-alpn=" + b"".join(bytes([len(p.encode("utf-8"))]) + p.encode("utf-8") for p in protocols).hex())
    else:
        if item.get("alterId", 0) not in (0,):
            raise ValueError("Quantumult X VMess output supports AEAD only")
        cipher = item.get("cipher") or "auto"
        if cipher == "auto":
            cipher = "aes-128-gcm"
        if cipher not in {"aes-128-gcm", "chacha20-poly1305", "chacha20-ietf-poly1305", "none"}:
            raise ValueError("Quantumult X VMess cipher is unsupported")
        fields.extend(["method=" + value("cipher", cipher), "password=" + value("UUID", item.get("uuid", ""))])
        if item.get("tls"):
            fields.extend(["obfs=over-tls", "tls-verification=" + _loon_bool(not item.get("skip-cert-verify", False))])
            if item.get("servername"):
                fields.append("obfs-host=" + value("server name", item["servername"]))
        elif item.get("servername") or item.get("skip-cert-verify"):
            raise ValueError("Quantumult X VMess TLS options require TLS")
    fields.extend(["udp-relay=" + _loon_bool(item.get("udp", False)), "tag=" + name])
    return ("shadowsocks" if kind in {"ss", "ssr"} else kind) + "=" + server + ":" + str(port) + ", " + ", ".join(fields)


def build_quantumult_x(source: dict) -> str:
    """Render the shared rules as a standalone Quantumult X configuration."""
    chains = [chain for chain in normalize_proxy_chains(source.get("_proxy_chains")) if chain["enabled"]]
    if len(chains) > 1:
        raise ValueError("Quantumult X experimental chaining supports only one enabled chain")
    policy = _rule_policy(source)
    settings = policy["quantumult_x_settings"]
    # The normal empty policy is Clash-oriented. For Quantumult X, use the
    # native remote filter set as the ad/application layer instead.
    if policy["preset"] == "full" and policy["include_ads"] and policy["include_geo"]:
        qx_source = copy.deepcopy(source)
        qx_policy = copy.deepcopy(policy)
        qx_policy.update({"preset": "custom", "include_ads": False, "include_geo": False, "include_c_trader": False})
        qx_source["_rule_policy"] = qx_policy
        source = qx_source
        policy = _rule_policy(source)
        settings = policy["quantumult_x_settings"]
    if policy["region_mode"] != "select" or policy["service_mode"] != "select" or any(g["mode"] != "select" for g in policy["custom_node_groups"]):
        raise ValueError("Quantumult X output currently requires manual policy groups")
    if any(policy[key] for key in ("loon_rules", "loon_rule_sets", "loon_plugins", "loon_rewrites")):
        raise ValueError("Quantumult X cannot translate Loon-specific rules or plugins")
    if policy["loon_geo_preset"] != "off" or policy["loon_dns_servers"] != ["system", "223.5.5.5", "119.29.29.29"]:
        raise ValueError("Quantumult X cannot translate Loon-specific DNS or geographic settings")
    # QX uses rule-based routing, not the detour nodes generated by normalize_proxies.
    base_source = {**source, "_proxy_chains": []}
    proxies = [p for p in normalize_proxies(base_source) if not p.get("_chain_internal")]
    nodes = [_quantumult_x_node(p) for p in proxies]
    loon = build_loon(base_source)
    section = loon.split("[Proxy Group]\n", 1)[1].split("\n[", 1)[0]
    groups = []
    for line in section.splitlines():
        if " = " not in line:
            continue
        name, body = line.split(" = ", 1)
        parts = body.split(",")
        mode = parts.pop(0)
        if mode not in {"select", "url-test"}:
            raise ValueError("Quantumult X unsupported policy group mode")
        members = [p for p in parts if not p.startswith(("url =", "interval ="))]
        members = [{"DIRECT": "direct", "REJECT": "reject"}.get(p, p) for p in members]
        groups.append(("static" if mode == "select" else "url-latency-benchmark") + "=" + name + ", " + ", ".join(members))
    existing_groups = {line.split("=", 1)[1].split(",", 1)[0] for line in groups}
    aliases = {
        "兜底策略": ["proxy", "节点选择", "direct"],
        "大陆抖音": ["direct"],
        "海外抖音": ["TikTok", "节点选择", "direct"],
        "谷歌服务": ["Google", "节点选择", "direct"],
        "电报消息": ["Telegram", "节点选择", "direct"],
        "Spotify": ["流媒体", "节点选择", "direct"],
        "人工智能": ["AI服务", "节点选择", "direct"],
        "苹果服务": ["Apple", "节点选择", "direct"],
        "香港节点": ["香港", "节点选择", "direct"],
        "台湾节点": ["台湾", "节点选择", "direct"],
        "美国节点": ["美国", "节点选择", "direct"],
        "日本节点": ["日本", "节点选择", "direct"],
        "韩国节点": ["韩国", "节点选择", "direct"],
        "狮城节点": ["新加坡", "节点选择", "direct"],
    }
    for alias, members in aliases.items():
        if alias not in existing_groups and all(member in {"direct", "proxy"} or member in existing_groups for member in members):
            groups.append("static=" + alias + ", " + ", ".join(members))
            existing_groups.add(alias)
    rule_section = loon.split("[Rule]\n", 1)[1].split("\n[", 1)[0]
    kinds = {"DOMAIN": "host", "DOMAIN-SUFFIX": "host-suffix", "DOMAIN-KEYWORD": "host-keyword", "IP-CIDR": "ip-cidr", "IP-CIDR6": "ip6-cidr", "GEOIP": "geoip", "FINAL": "final"}
    rules = []
    for line in rule_section.splitlines():
        parts = line.split(",")
        if not parts or parts[0] not in kinds:
            raise ValueError("Quantumult X unsupported rule")
        if "no-resolve" in parts:
            raise ValueError("Quantumult X cannot preserve no-resolve IP rules")
        parts[0] = kinds[parts[0]]
        parts = [{"DIRECT": "direct", "REJECT": "reject"}.get(p, p) for p in parts]
        rules.append(", ".join(parts))
    if chains:
        chain = chains[0]
        if len(chain["hops"]) != 2 or chain.get("health_check"):
            raise ValueError("Quantumult X experimental chaining requires two nodes and no whole-chain health check")
        chain_domains = list(dict.fromkeys([
            *(domain.lower() for name, domains, _ in SERVICES if name in settings["chain_services"] for domain in domains),
            *settings["chain_domains"],
        ]))
        if not chain_domains:
            raise ValueError("Quantumult X chain requires at least one service or domain suffix in chain_domains")
        resolved_groups = _resolved_custom_node_groups(proxies, policy)
        hops = resolve_chain_hops(chain, proxies, {name: group["members"] for name, group in resolved_groups.items()})
        if hops[0] in resolved_groups:
            raise ValueError("Quantumult X experimental chaining requires a concrete entry node")
        entry = next(p for p in proxies if p["name"] == hops[0])
        exit_node = next(p for p in proxies if p["name"] == hops[1])
        try:
            exit_ip = ipaddress.ip_address(exit_node["server"])
        except ValueError as exc:
            raise ValueError("Quantumult X chain exit server must be a fixed IPv4 address") from exc
        if exit_ip.version != 4:
            raise ValueError("Quantumult X chain exit server must be a fixed IPv4 address")
        if any(str(p.get("server")) == str(exit_ip) for p in proxies if p is not exit_node):
            raise ValueError("Quantumult X chain exit IP must not be shared by another node")
        if any(str(entry.get("server", "")).lower() == domain or str(entry.get("server", "")).lower().endswith("." + domain) for domain in chain_domains):
            raise ValueError("Quantumult X chain domains must not match the entry server")
        if settings["server_remote"]:
            raise ValueError("Quantumult X chain cannot validate remote node IP conflicts; remove server_remote")
        rules = [f"ip-cidr, {exit_ip}/32, {hops[0]}", *[f"host-suffix, {domain}, {hops[1]}, via-interface=%TUN%" for domain in chain_domains], *rules]
    filters = []
    known_policies = {"direct", "reject", "proxy"} | {line.split("=", 1)[1].split(",", 1)[0] for line in groups}
    for entry in policy["quantumult_x_filters"]:
        outbound = {"DIRECT": "direct", "REJECT": "reject", "PROXY": "proxy"}.get(entry["force_policy"], entry["force_policy"])
        if outbound and outbound not in known_policies:
            raise ValueError("Quantumult X remote filter references a disabled or missing policy")
        parts = [entry["url"], "tag=" + entry["tag"]]
        if outbound:
            parts.append("force-policy=" + outbound)
        if entry.get("img_url"):
            parts.append("img-url=" + entry["img_url"])
        parts.extend(["update-interval=" + str(entry["update_interval"]), "opt-parser=" + _loon_bool(entry.get("opt_parser", False)), "enabled=" + _loon_bool(entry["enabled"])])
        filters.append(", ".join(parts))
    general = [
        "server_check_url=" + settings["server_check_url"],
        "server_check_timeout=" + str(settings["server_check_timeout"]),
        "fallback_udp_policy=" + settings["fallback_udp_policy"],
    ]
    if settings["profile_img_url"]:
        general.append("profile_img_url=" + settings["profile_img_url"])
    if settings["dns_exclusion_list"]:
        general.append("dns_exclusion_list=" + ", ".join(settings["dns_exclusion_list"]))
    if settings["geo_location_checker"]:
        general.append("geo_location_checker=" + ", ".join(settings["geo_location_checker"]))
    if settings["resource_parser_url"]:
        general.append("resource_parser_url=" + settings["resource_parser_url"])
    if settings["excluded_routes"]:
        general.append("excluded_routes=" + ", ".join(settings["excluded_routes"]))
    if settings["udp_whitelist"]:
        general.append("udp_whitelist=" + ", ".join(settings["udp_whitelist"]))
    if settings["udp_drop_list"]:
        general.append("udp_drop_list=" + ", ".join(settings["udp_drop_list"]))
    dns_lines = []
    if settings["dns"]["no_system"]:
        dns_lines.append("no-system")
    if settings["dns"]["no_ipv6"]:
        dns_lines.append("no-ipv6")
    dns_lines.extend("server=" + item for item in settings["dns"]["servers"])
    dns_lines.extend("server=" + item for item in settings["dns"]["server_rules"])
    server_remote = []
    for entry in settings["server_remote"]:
        parts = [entry["url"]]
        if entry["tag"]:
            parts.append("tag=" + entry["tag"])
        if entry.get("img_url"):
            parts.append("img-url=" + entry["img_url"])
        parts.extend([
            "update-interval=" + str(entry["update_interval"]),
            "opt-parser=" + _loon_bool(entry["opt_parser"]),
            "enabled=" + _loon_bool(entry["enabled"]),
        ])
        server_remote.append(", ".join(parts))
    rewrite_remote = []
    for entry in settings["rewrite_remote"]:
        parts = [entry["url"]]
        if entry["tag"]:
            parts.append("tag=" + entry["tag"])
        parts.extend([
            "update-interval=" + str(entry["update_interval"]),
            "opt-parser=" + _loon_bool(entry["opt_parser"]),
            "enabled=" + _loon_bool(entry["enabled"]),
        ])
        rewrite_remote.append(", ".join(parts))
    tasks = []
    for entry in settings["tasks"]:
        parts = [entry["schedule"] + " " + entry["url"]]
        if entry["tag"]:
            parts.append("tag=" + entry["tag"])
        if entry["img_url"]:
            parts.append("img-url=" + entry["img_url"])
        parts.append("enabled=" + _loon_bool(entry["enabled"]))
        tasks.append(", ".join(parts))
    mitm = settings["mitm"]
    mitm_lines = []
    if mitm["hostname"]:
        mitm_lines.append("hostname = " + ", ".join(mitm["hostname"]))
    mitm_lines.append("skip_validating_cert = " + _loon_bool(mitm["skip_validating_cert"]))
    if mitm["passphrase"]:
        mitm_lines.append("passphrase = " + mitm["passphrase"])
    if mitm["p12"]:
        mitm_lines.append("p12 = " + mitm["p12"])
    sections = [
        "# ConfigHarbor Quantumult X profile",
        "[general]", *general,
        "", "[dns]", *dns_lines,
        "", "[policy]", *groups,
        "", "[server_local]", *nodes,
        "", "[server_remote]", *server_remote,
        "", "[filter_local]", *rules,
        "", "[filter_remote]", *filters,
        "", "[rewrite_local]", *settings["rewrite_local"],
        "", "[rewrite_remote]", *rewrite_remote,
        "", "[task_local]", *tasks,
        "", "[http_backend]", *settings["http_backend"],
        "", "[mitm]", *mitm_lines,
        "",
    ]
    return "\n".join(sections)


def _validate_egern_fingerprint(value: object, protocol: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(r"(?:[0-9A-Fa-f]{2}[:-]?){31}[0-9A-Fa-f]{2}", value):
        raise ValueError(f"Egern {protocol} fingerprint_sha256 must contain 32 hexadecimal bytes")


def _egern_positive_integer(value: object, label: str) -> int:
    if isinstance(value, bool) or not (
        isinstance(value, int) or isinstance(value, str) and re.fullmatch(r"[0-9]+", value)
    ):
        raise ValueError(f"Egern {label} must be a positive integer")
    result = int(value)
    if result <= 0:
        raise ValueError(f"Egern {label} must be a positive integer")
    return result


def _validate_egern_port_hopping(value: object, protocol: str) -> None:
    if not isinstance(value, str) or not value or len(value) > 128:
        raise ValueError(f"Egern {protocol} port_hopping is invalid")
    for part in value.split(","):
        bounds = part.split("-")
        if len(bounds) not in {1, 2} or any(not re.fullmatch(r"[0-9]+", bound) for bound in bounds):
            raise ValueError(f"Egern {protocol} port_hopping is invalid")
        ports = [int(bound) for bound in bounds]
        if any(not 1 <= port <= 65535 for port in ports) or len(ports) == 2 and ports[0] > ports[1]:
            raise ValueError(f"Egern {protocol} port_hopping is invalid")


def _egern_single_http_value(value: object, label: str, default: str) -> str:
    if value is None or value == "" or value == []:
        return default
    if isinstance(value, list):
        if len(value) != 1:
            raise ValueError(f"Egern {label} must contain exactly one value")
        value = value[0]
    if not isinstance(value, str) or not value:
        raise ValueError(f"Egern {label} is invalid")
    return value


def _egern_http_headers(value: object, label: str) -> dict:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"Egern {label} must be an object")
    return {
        key: _egern_single_http_value(header, f"{label} {key}", "")
        for key, header in value.items()
    }


def build_egern(source: dict) -> dict:
    """Compile a bounded Egern profile without assuming Clash rule equivalence."""
    policy = _rule_policy(source)
    if policy["egern_dns_preset"] == "default" and policy["dns_preset"] != "current" and "dns" not in policy["egern_settings"]:
        raise ValueError("Egern output does not support the selected Clash DNS preset")
    if _rule_providers(source) or _has_engine_rule_providers(source):
        raise ValueError("Egern output does not support imported rule providers yet")
    clash_rules = _engine_rules(source, "clash")
    if any(rule.get("type") == "GEOSITE" for rule in clash_rules):
        raise ValueError("Egern output does not support Clash GEOSITE rules")
    if policy["region_mode"] not in {"select", "url-test", "load-balance", "fallback"} or policy["service_mode"] not in {"select", "url-test", "load-balance", "fallback"}:
        raise ValueError("Egern output does not support this policy group mode")
    proxies = normalize_proxies(source)
    groups = _resolved_custom_node_groups(proxies, policy)
    if any(g["mode"] not in {"select", "url-test", "load-balance", "fallback"} for g in groups.values()):
        raise ValueError("Egern custom groups do not support this policy group mode")
    chain_groups = chain_strategy_groups(proxies)
    if any(g["health_check"]["mode"] not in {"url-test", "fallback", "load-balance"} for g in chain_groups):
        raise ValueError("Egern chains do not support this policy group mode")
    nodes = []
    for p in proxies:
        if p.get("type") == "anytls" and "tls" in p:
            tls_options = p["tls"]
            if not isinstance(tls_options, dict) or set(tls_options) - {"enabled", "server_name", "insecure", "alpn", "reality"}:
                raise ValueError("Egern AnyTLS node has unsupported TLS options")
            if tls_options.get("enabled", True) is not True:
                raise ValueError("Egern AnyTLS requires TLS")
            for nested, flat in (("server_name", "sni"), ("insecure", "skip-cert-verify"), ("alpn", "alpn")):
                if nested in tls_options and flat in p and tls_options[nested] != p[flat]:
                    raise ValueError(f"Egern AnyTLS has conflicting {flat} options")
            if "reality" in tls_options:
                reality = tls_options["reality"]
                if not isinstance(reality, dict) or set(reality) - {"enabled", "public_key", "short_id"}:
                    raise ValueError("Egern AnyTLS has unsupported Reality options")
                if not isinstance(reality.get("enabled", False), bool) or any(key in reality and not isinstance(reality[key], str) for key in ("public_key", "short_id")):
                    raise ValueError("Egern AnyTLS has invalid Reality options")
                if reality.get("enabled", False) and (not reality.get("public_key") or tls_options.get("insecure") or p.get("skip-cert-verify")):
                    raise ValueError("Egern AnyTLS Reality options are unsupported or incomplete")
        node = _clash_proxy(p)
        kind = node.get("type")
        common = {"name", "type", "server", "port", "udp", "dialer-proxy"}
        fields = {"ss": common | {"cipher", "password", "plugin", "plugin-opts", "udp_port", "udp-port", "obfs_uri", "obfs-uri", "shadow-tls", "shadow_tls"},
                  "ssr": common | {"cipher", "password", "protocol", "protocol-param", "obfs", "obfs-param"},
                  "vless": common | {"uuid", "tls", "servername", "client-fingerprint", "skip-cert-verify", "alpn", "encryption", "flow", "reality-opts", "network", "ws-opts", "grpc-opts", "http-opts", "h2-opts", "fingerprint_sha256", "shadow-tls", "shadow_tls"},
                  "vmess": common | {"uuid", "tls", "servername", "skip-cert-verify", "alpn", "alterId", "cipher", "network", "ws-opts", "grpc-opts", "http-opts", "h2-opts", "legacy", "fingerprint_sha256", "shadow-tls", "shadow_tls"},
                  "trojan": common | {"password", "sni", "skip-cert-verify", "network", "ws-opts", "reality-opts", "client-fingerprint", "fingerprint_sha256", "shadow-tls", "shadow_tls"},
                  "hysteria2": common | {"password", "sni", "skip-cert-verify", "obfs", "obfs-password", "fingerprint_sha256", "port_hopping", "port_hopping_interval", "bandwidth"},
                  "tuic": common | {"uuid", "password", "sni", "skip-cert-verify", "alpn", "congestion-controller", "udp-relay-mode", "version", "fingerprint_sha256", "port_hopping", "port_hopping_interval"},
                  "wireguard": common | {"private-key", "public-key", "ip", "ipv6", "allowed-ips", "pre-shared-key", "mtu", "persistent-keepalive", "reserved", "dns"},
                  "snell": common | {"psk", "version", "obfs-opts", "reuse", "mode", "userkey"},
                  "ssh": common | {"user", "password", "private-key", "private-key-passphrase", "host-key", "host-key-algorithms", "shadow-tls", "shadow_tls"},
                  "http": common | {"username", "password", "tls", "servername", "sni", "skip-cert-verify", "fingerprint_sha256", "reality-opts", "headers", "shadow-tls", "shadow_tls"},
                  "socks5": common | {"username", "password", "tls", "servername", "sni", "skip-cert-verify", "fingerprint_sha256", "reality-opts", "shadow-tls", "shadow_tls"},
                  "anytls": common | {"password", "sni", "skip-cert-verify", "alpn", "fingerprint_sha256", "shadow-tls", "shadow_tls"}}
        if kind not in fields:
            raise ValueError(f"Egern output does not support protocol: {kind}")
        common_options = {}
        for output_name, aliases in {
            "tfo": ("tfo", "fast-open", "fast_open"),
            "block_quic": ("block_quic", "block-quic"),
            "ip_version": ("ip_version", "ip-version"),
        }.items():
            present = [(alias, node.pop(alias)) for alias in aliases if alias in node]
            if present and any(value != present[0][1] for _, value in present[1:]):
                raise ValueError(f"Egern {kind} has conflicting {output_name} options")
            if present:
                common_options[output_name] = present[0][1]
        for field in ("tfo", "block_quic"):
            if field in common_options and type(common_options[field]) is not bool:
                raise ValueError(f"Egern {kind} {field} must be a boolean")
        if "tfo" in common_options and kind not in {"ss", "snell", "trojan", "vless", "vmess", "anytls", "http", "socks5", "ssh"}:
            raise ValueError(f"Egern {kind} does not support TCP Fast Open")
        if "ip_version" in common_options and (
            not isinstance(common_options["ip_version"], str) or common_options["ip_version"] not in {
                "dual_stack", "v4_only", "v6_only", "v4_prefer", "v6_prefer"
            }
        ):
            raise ValueError(f"Egern {kind} ip_version is invalid")
        shadow_tls_values = [(field, node.pop(field)) for field in ("shadow-tls", "shadow_tls") if field in node]
        if shadow_tls_values and kind not in {"ss", "trojan", "anytls", "socks5", "http", "ssh", "vless", "vmess"}:
            raise ValueError(f"Egern {kind} does not support ShadowTLS")
        shadow_tls = None
        if shadow_tls_values:
            if any(value != shadow_tls_values[0][1] for _, value in shadow_tls_values[1:]):
                raise ValueError(f"Egern {kind} has conflicting ShadowTLS options")
            raw_shadow_tls = shadow_tls_values[0][1]
            if not isinstance(raw_shadow_tls, dict) or set(raw_shadow_tls) - {"password", "servername", "sni", "host"}:
                raise ValueError(f"Egern {kind} ShadowTLS supports password and SNI only")
            password = raw_shadow_tls.get("password")
            sni_values = [raw_shadow_tls[key] for key in ("sni", "servername", "host") if key in raw_shadow_tls]
            if sni_values and any(value != sni_values[0] for value in sni_values[1:]):
                raise ValueError(f"Egern {kind} has conflicting ShadowTLS SNI options")
            sni = sni_values[0] if sni_values else None
            if not isinstance(password, str) or not password:
                raise ValueError(f"Egern {kind} ShadowTLS requires a password")
            if sni is not None and (not isinstance(sni, str) or not sni):
                raise ValueError(f"Egern {kind} ShadowTLS SNI is invalid")
            shadow_tls = {"password": password, **({"sni": sni} if sni else {})}
        if kind == "ss":
            # Mihomo's Shadowsocks certificate options belong to specific plugins.
            node.pop("skip-cert-verify", None)
            for output_name, aliases in {
                "udp_port": ("udp_port", "udp-port"),
                "obfs_uri": ("obfs_uri", "obfs-uri"),
            }.items():
                present = [(alias, node.pop(alias)) for alias in aliases if alias in node]
                if present and any(value != present[0][1] for _, value in present[1:]):
                    raise ValueError(f"Egern Shadowsocks has conflicting {output_name} options")
                if present:
                    common_options[output_name] = present[0][1]
            if "udp_port" in common_options and (
                type(common_options["udp_port"]) is not int or not 1 <= common_options["udp_port"] <= 65535
            ):
                raise ValueError("Egern Shadowsocks udp_port must be between 1 and 65535")
            if "obfs_uri" in common_options and (
                not isinstance(common_options["obfs_uri"], str) or not common_options["obfs_uri"]
            ):
                raise ValueError("Egern Shadowsocks obfs_uri is invalid")
        extra = set(node) - fields[kind]
        if extra:
            raise ValueError(f"Egern {kind} node has unsupported fields: {', '.join(sorted(extra))}")
        if not node.get("server") or not node.get("port"):
            raise ValueError(f"Egern {kind} node requires server and port")
        item = {"name": node["name"], "server": node["server"], "port": node["port"], "udp_relay": bool(node.get("udp", False))}
        item.update(common_options)
        if shadow_tls:
            item["shadow_tls"] = shadow_tls
        if node.get("dialer-proxy"):
            item["prev_hop"] = node["dialer-proxy"]
        if kind == "wireguard":
            if not node.get("private-key") or not node.get("public-key") or not (node.get("ip") or node.get("ipv6")):
                raise ValueError("Egern WireGuard requires keys and a local address")
            for field in ("private-key", "public-key", "pre-shared-key"):
                if field in node and node[field]:
                    try:
                        key = base64.b64decode(node[field], validate=True)
                        if len(key) != 32:
                            raise ValueError()
                    except (ValueError, TypeError) as exc:
                        raise ValueError(f"Egern WireGuard {field} must be a base64-encoded 32-byte key") from exc
            if set(node.get("allowed-ips", [])) != {"0.0.0.0/0", "::/0"} or node.get("udp") is False:
                raise ValueError("Egern WireGuard cannot preserve custom allowed-ips or disabled UDP")
            for field, version in (("ip", 4), ("ipv6", 6)):
                if node.get(field):
                    try:
                        if ipaddress.ip_interface(node[field]).version != version:
                            raise ValueError()
                    except ValueError as exc:
                        raise ValueError(f"Egern WireGuard {field} is invalid") from exc
            reserved = node.get("reserved")
            if reserved is not None and (not isinstance(reserved, list) or len(reserved) != 3 or any(type(x) is not int or not 0 <= x <= 255 for x in reserved)):
                raise ValueError("Egern WireGuard reserved must contain three bytes")
            dns = node.get("dns")
            if dns is not None and (not isinstance(dns, list) or any(not isinstance(x, str) or not x for x in dns)):
                raise ValueError("Egern WireGuard DNS servers must be a list")
            item.pop("udp_relay")
            item.update(private_key=node["private-key"], peer_public_key=node["public-key"])
            for old, new in (("ip", "local_ipv4"), ("ipv6", "local_ipv6"), ("pre-shared-key", "preshared_key"), ("reserved", "reserved"), ("dns", "dns_servers")):
                if node.get(old):
                    item[new] = node[old]
            for old, new in (("mtu", "mtu"), ("persistent-keepalive", "keepalive")):
                if old in node:
                    try:
                        item[new] = int(node[old])
                    except (TypeError, ValueError) as exc:
                        raise ValueError(f"Egern WireGuard {old} must be an integer") from exc
                    if item[new] < 0:
                        raise ValueError(f"Egern WireGuard {old} cannot be negative")
            nodes.append({"wireguard": item})
            continue
        if kind == "snell":
            version = node.get("version", 1)
            if not node.get("psk") or isinstance(version, bool) or not isinstance(version, int) or version not in {1, 2, 3, 4, 5}:
                raise ValueError("Egern Snell requires a PSK and version 1-5")
            if node.get("udp") and version not in {3, 4, 5}:
                raise ValueError("Egern Snell UDP relay requires version 3, 4 or 5")
            if node.get("userkey") or node.get("mode"):
                raise ValueError("Egern Snell userkey and mode options are unsupported")
            if node.get("reuse") and version != 4:
                raise ValueError("Egern Snell connection reuse is only supported by version 4")
            item.pop("udp_relay")
            item.update(psk=node["psk"], version=version)
            if node.get("reuse"):
                item["reuse"] = True
            opts = node.get("obfs-opts")
            if opts:
                if not isinstance(opts, dict) or set(opts) - {"mode", "host"} or opts.get("mode") not in {"http", "tls"}:
                    raise ValueError("Egern Snell supports only http or tls obfuscation")
                item["obfs"] = opts["mode"]
                if opts.get("host"):
                    item["obfs_host"] = opts["host"]
            nodes.append({"snell": item})
            continue
        if kind == "ssh":
            if not node.get("user") or not (node.get("password") or node.get("private-key")):
                raise ValueError("Egern SSH requires a username and password or private key")
            if node.get("private-key-passphrase") or node.get("host-key-algorithms"):
                raise ValueError("Egern SSH private-key passphrase and host-key algorithms are unsupported")
            item.pop("udp_relay")
            item["username"] = node["user"]
            if node.get("password"):
                item["password"] = node["password"]
            if node.get("private-key"):
                item["private_key"] = node["private-key"]
            if node.get("host-key"):
                item["host_keys"] = [node["host-key"]] if isinstance(node["host-key"], str) else node["host-key"]
            nodes.append({"ssh": item})
            continue
        if kind == "tuic":
            if not node.get("uuid") or not node.get("password") or node.get("version", 5) != 5:
                raise ValueError("Egern TUIC requires a UUID, password and version 5")
            if node.get("congestion-controller"):
                raise ValueError("Egern TUIC congestion control mapping is not supported")
            mode = node.get("udp-relay-mode", "native") or "native"
            if mode not in {"native", "quic"} or node.get("udp") is False:
                raise ValueError("Egern TUIC UDP relay settings are unsupported")
            item.pop("udp_relay")
            item.update(uuid=node["uuid"], password=node["password"], udp_relay_mode=mode,
                        skip_tls_verify=bool(node.get("skip-cert-verify", False)))
            if node.get("sni"):
                item["sni"] = node["sni"]
            if node.get("alpn"):
                item["alpn"] = node["alpn"]
            if node.get("fingerprint_sha256"):
                _validate_egern_fingerprint(node["fingerprint_sha256"], "TUIC")
                item["fingerprint_sha256"] = node["fingerprint_sha256"]
            if node.get("port_hopping"):
                _validate_egern_port_hopping(node["port_hopping"], "TUIC")
                item["port_hopping"] = node["port_hopping"]
            if "port_hopping_interval" in node:
                item["port_hopping_interval"] = _egern_positive_integer(
                    node["port_hopping_interval"], "TUIC port_hopping_interval"
                )
            nodes.append({"tuic": item})
            continue
        if kind == "hysteria2":
            if not node.get("password"):
                raise ValueError("Egern Hysteria2 requires a password")
            if node.get("udp") is False:
                raise ValueError("Egern Hysteria2 cannot preserve disabled UDP relay")
            obfs, obfs_password = node.get("obfs"), node.get("obfs-password")
            if obfs not in (None, "", "salamander") or bool(obfs) != bool(obfs_password):
                raise ValueError("Egern Hysteria2 supports salamander with a password only")
            item.pop("udp_relay")
            item["auth"] = node["password"]
            if node.get("sni"):
                item["sni"] = node["sni"]
            item["skip_tls_verify"] = bool(node.get("skip-cert-verify", False))
            if obfs:
                item.update(obfs=obfs, obfs_password=obfs_password)
            for field in ("fingerprint_sha256", "port_hopping"):
                if field in node:
                    item[field] = node[field]
            if "port_hopping" in item:
                _validate_egern_port_hopping(item["port_hopping"], "Hysteria2")
            if "fingerprint_sha256" in item:
                _validate_egern_fingerprint(item["fingerprint_sha256"], "Hysteria2")
            for field in ("port_hopping_interval", "bandwidth"):
                if field in node:
                    item[field] = _egern_positive_integer(node[field], f"Hysteria2 {field}")
            nodes.append({"hysteria2": item})
            continue
        if kind in {"http", "socks5"}:
            if kind == "http" and node.get("udp"):
                raise ValueError("Egern HTTP proxy does not support UDP relay")
            for field in ("username", "password"):
                if node.get(field):
                    item[field] = node[field]
            output_kind = kind
            if node.get("servername") and node.get("sni") and node["servername"] != node["sni"]:
                raise ValueError(f"Egern {kind} has conflicting TLS server names")
            sni = node.get("servername") or node.get("sni")
            if node.get("tls"):
                output_kind = "https" if kind == "http" else "socks5_tls"
                if sni:
                    item["sni"] = sni
                item["skip_tls_verify"] = bool(node.get("skip-cert-verify", False))
                reality = node.get("reality-opts")
                if reality:
                    if not isinstance(reality, dict) or set(reality) - {"public-key", "short-id"} or not reality.get("public-key"):
                        raise ValueError(f"Egern {kind} Reality settings are incomplete or unsupported")
                    if node.get("skip-cert-verify") or node.get("fingerprint_sha256"):
                        raise ValueError(f"Egern {kind} Reality conflicts with certificate verification options")
                    item.pop("skip_tls_verify")
                    item["reality"] = {
                        "public_key": reality["public-key"],
                        **({"short_id": reality["short-id"]} if reality.get("short-id") else {}),
                    }
                elif node.get("fingerprint_sha256"):
                    _validate_egern_fingerprint(node["fingerprint_sha256"], kind)
                    item.pop("skip_tls_verify")
                    item["fingerprint_sha256"] = node["fingerprint_sha256"]
            elif sni or node.get("skip-cert-verify") or node.get("fingerprint_sha256") or node.get("reality-opts"):
                raise ValueError(f"Egern {kind} TLS options require TLS")
            if kind == "http":
                item.pop("udp_relay")
                headers = node.get("headers")
                if headers is not None:
                    if not isinstance(headers, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in headers.items()):
                        raise ValueError("Egern HTTP headers must contain string values")
                    item["headers"] = copy.deepcopy(headers)
            nodes.append({output_kind: item})
            continue
        if kind == "anytls":
            if not node.get("password"):
                raise ValueError("Egern AnyTLS node requires a password")
            if node.get("alpn"):
                raise ValueError("Egern AnyTLS ALPN mapping is not supported")
            item["password"] = node["password"]
            if node.get("sni"):
                item["sni"] = node["sni"]
            if node.get("fingerprint_sha256"):
                _validate_egern_fingerprint(node["fingerprint_sha256"], "AnyTLS")
                item["fingerprint_sha256"] = node["fingerprint_sha256"]
            # Egern defaults AnyTLS verification off, unlike the source format.
            item["skip_tls_verify"] = bool(node.get("skip-cert-verify", False))
            nested_reality = p.get("tls", {}).get("reality", {}) if isinstance(p.get("tls"), dict) else {}
            if nested_reality.get("enabled", False):
                if node.get("fingerprint_sha256"):
                    raise ValueError("Egern AnyTLS Reality does not use fingerprint_sha256")
                item.pop("skip_tls_verify")
                item["reality"] = {"public_key": nested_reality["public_key"], **({"short_id": nested_reality["short_id"]} if nested_reality.get("short_id") else {})}
            nodes.append({"anytls": item})
            continue
        if kind == "ss":
            methods = {
                "2022-blake3-aes-128-gcm", "2022-blake3-aes-256-gcm", "2022-blake3-chacha20-poly1305",
                "chacha20-poly1305", "aes-256-gcm", "aes-128-gcm", "none", "table", "rc4", "rc4-md5",
                "aes-128-cfb", "aes-192-cfb", "aes-256-cfb", "aes-128-ctr", "aes-192-ctr", "aes-256-ctr",
                "bf-cfb", "camellia-128-cfb", "camellia-192-cfb", "camellia-256-cfb", "cast5-cfb", "des-cfb",
                "idea-cfb", "rc2-cfb", "seed-cfb", "salsa20", "chacha20", "chacha20-ietf",
            }
            if node.get("cipher") not in methods or not node.get("password"):
                raise ValueError("Egern Shadowsocks requires a supported cipher and password")
            item.update(method={"chacha20-ietf-poly1305": "chacha20-poly1305"}.get(node["cipher"], node["cipher"]), password=node["password"])
            if node.get("plugin") or node.get("plugin-opts"):
                opts = node.get("plugin-opts")
                if node.get("plugin") != "obfs" or not isinstance(opts, dict) or set(opts) - {"mode", "host", "uri"} or opts.get("mode") not in {"http", "tls"}:
                    raise ValueError("Egern Shadowsocks supports only simple-obfs http or tls")
                item["obfs"] = opts["mode"]
                if opts.get("host"):
                    item["obfs_host"] = opts["host"]
                if opts.get("uri"):
                    if "obfs_uri" in item and item["obfs_uri"] != opts["uri"]:
                        raise ValueError("Egern Shadowsocks has conflicting obfs_uri options")
                    item["obfs_uri"] = opts["uri"]
            nodes.append({"shadowsocks": item})
            continue
        if kind == "ssr":
            cipher = str(node.get("cipher", "")).strip().lower()
            cipher = "none" if cipher == "plain" else cipher
            methods = {"none", "dummy", "rc4-md5", "aes-128-cfb", "aes-192-cfb", "aes-256-cfb",
                       "aes-128-ctr", "aes-192-ctr", "aes-256-ctr", "chacha20", "chacha20-ietf", "xchacha20"}
            protocol = str(node.get("protocol") or "origin").lower()
            obfs = str(node.get("obfs") or "plain").lower()
            if cipher not in methods or not node.get("password"):
                raise ValueError("Egern ShadowsocksR requires a supported cipher and password")
            if protocol not in {"origin", "auth_sha1_v4", "auth_aes128_md5", "auth_aes128_sha1", "auth_chain_a", "auth_chain_b"}:
                raise ValueError("Egern ShadowsocksR protocol is unsupported")
            if obfs not in {"plain", "http_simple", "http_post", "random_head", "tls1.2_ticket_auth", "tls1.2_ticket_fastauth"}:
                raise ValueError("Egern ShadowsocksR obfs is unsupported")
            item.update(method=cipher, password=node["password"], protocol=protocol, obfs=obfs)
            for source_field, output_field in (("protocol-param", "protocol_param"), ("obfs-param", "obfs_param")):
                if node.get(source_field):
                    item[output_field] = node[source_field]
            nodes.append({"shadowsocksr": item})
            continue
        if kind == "trojan":
            if not node.get("password"):
                raise ValueError("Egern Trojan node requires a password")
            item["password"] = node["password"]
            if node.get("sni"):
                item["sni"] = node["sni"]
            if node.get("skip-cert-verify"):
                item["skip_tls_verify"] = True
            if node.get("fingerprint_sha256"):
                _validate_egern_fingerprint(node["fingerprint_sha256"], "Trojan")
                item["fingerprint_sha256"] = node["fingerprint_sha256"]
            network = node.get("network", "tcp") or "tcp"
            if network not in {"tcp", "ws"}:
                raise ValueError("Egern Trojan currently supports TCP and WebSocket")
            if node.get("client-fingerprint"):
                raise ValueError("Egern Trojan client fingerprint mapping is not supported")
            reality = node.get("reality-opts")
            if reality is not None:
                if network != "tcp" or not isinstance(reality, dict) or set(reality) - {"public-key", "short-id"} or not reality.get("public-key") or node.get("skip-cert-verify") or node.get("fingerprint_sha256"):
                    raise ValueError("Egern Trojan Reality options are unsupported or incomplete")
                item["reality"] = {"public_key": reality["public-key"], **({"short_id": reality["short-id"]} if reality.get("short-id") else {})}
            if network == "ws":
                ws = node.get("ws-opts", {})
                if not isinstance(ws, dict) or set(ws) - {"path", "headers"} or not isinstance(ws.get("headers", {}), dict) or set(ws.get("headers", {})) - {"Host"}:
                    raise ValueError("Egern Trojan WebSocket headers are unsupported")
                item["websocket"] = {"path": ws.get("path", "/")}
                if ws.get("headers", {}).get("Host"):
                    item["websocket"]["host"] = ws["headers"]["Host"]
            nodes.append({"trojan": item})
            continue
        if kind == "vmess":
            if not node.get("uuid") or node.get("alterId", 0) != 0:
                raise ValueError("Egern VMess requires a UUID and alterId 0")
            cipher = node.get("cipher", "auto") or "auto"
            if cipher not in {"auto", "aes-128-gcm", "chacha20-poly1305", "none", "zero"}:
                raise ValueError("Egern VMess cipher is unsupported")
            item["security"] = cipher
            if "legacy" in node:
                if type(node["legacy"]) is not bool:
                    raise ValueError("Egern VMess legacy must be a boolean")
                item["legacy"] = node["legacy"]
        elif not node.get("uuid") or node.get("encryption", "none") != "none":
            raise ValueError("Egern VLESS requires a UUID and no VLESS encryption")
        if node.get("client-fingerprint"):
            raise ValueError("Egern VLESS client fingerprint mapping is not supported")
        network = node.get("network", "tcp") or "tcp"
        http2 = network == "h2" or network == "http" and bool(node.get("h2-opts"))
        if node.get("alpn") and not ((network == "grpc" or http2) and node["alpn"] == ["h2"]):
            raise ValueError(f"Egern {kind} ALPN mapping is not supported")
        item["user_id"] = node["uuid"]
        if node.get("flow"):
            if node["flow"] != "xtls-rprx-vision":
                raise ValueError("Egern VLESS flow is unsupported")
            item["flow"] = node["flow"]
        if network not in {"tcp", "ws", "grpc", "http", "h2"}:
            raise ValueError(f"Egern {kind} currently supports TCP, WebSocket, HTTP/1, HTTP/2 and gRPC")
        if (network != "ws" and node.get("ws-opts")) or (network != "grpc" and node.get("grpc-opts")):
            raise ValueError(f"Egern {kind} transport options do not match the network")
        if network not in {"http", "h2"} and (node.get("http-opts") or node.get("h2-opts")):
            raise ValueError(f"Egern {kind} HTTP transport options do not match the network")
        tls = bool(node.get("tls"))
        if network == "grpc" and not tls:
            raise ValueError(f"Egern {kind} gRPC requires TLS")
        if node.get("flow") and (not tls or network != "tcp"):
            raise ValueError("Egern VLESS vision flow requires TCP with TLS")
        reality = node.get("reality-opts")
        if node.get("fingerprint_sha256") and (not tls or reality):
            raise ValueError(f"Egern {kind} fingerprint_sha256 requires standard TLS")
        if reality is not None and (
            not tls or network not in {"tcp", "grpc"} or not isinstance(reality, dict) or
            set(reality) - {"public-key", "short-id"} or not reality.get("public-key") or
            node.get("fingerprint_sha256")
        ):
            raise ValueError("Egern VLESS Reality options are unsupported or incomplete")
        if network in {"http", "h2"}:
            http_options = node.get("http-opts") or {}
            h2_options = node.get("h2-opts") or {}
            if not isinstance(http_options, dict) or set(http_options) - {"method", "path", "headers"}:
                raise ValueError(f"Egern {kind} HTTP/1 options are unsupported")
            if not isinstance(h2_options, dict) or set(h2_options) - {"path", "host"}:
                raise ValueError(f"Egern {kind} HTTP/2 options are unsupported")
            if http_options and h2_options:
                raise ValueError(f"Egern {kind} cannot combine HTTP/1 and HTTP/2 options")
            if http2:
                method = _egern_single_http_value(http_options.get("method"), f"{kind} HTTP/2 method", "GET")
                path = _egern_single_http_value(h2_options.get("path"), f"{kind} HTTP/2 path", "/")
                host = _egern_single_http_value(h2_options.get("host"), f"{kind} HTTP/2 host", "")
                transport_kind = "http2"
                transport = {
                    "method": method, "path": path,
                    **({"headers": {"Host": host}} if host else {}),
                }
                if reality:
                    raise ValueError(f"Egern {kind} HTTP/2 transport cannot preserve Reality")
            else:
                if tls or node.get("servername") or node.get("skip-cert-verify") or node.get("fingerprint_sha256") or reality:
                    raise ValueError(f"Egern {kind} HTTP/1 transport cannot preserve TLS options")
                method = http_options.get("method", "GET")
                path = _egern_single_http_value(http_options.get("path"), f"{kind} HTTP/1 path", "/")
                transport_kind = "http1"
                transport = {
                    "method": _egern_single_http_value(method, f"{kind} HTTP/1 method", "GET"),
                    "path": path,
                    "headers": _egern_http_headers(http_options.get("headers"), f"{kind} HTTP/1 headers"),
                }
        elif network == "grpc":
            grpc = node.get("grpc-opts", {})
            if not isinstance(grpc, dict) or set(grpc) - {"grpc-service-name", "grpc-user-agent"}:
                raise ValueError(f"Egern {kind} gRPC options are unsupported")
            transport_kind, transport = "grpc", {"service_name": grpc.get("grpc-service-name", "")}
            if grpc.get("grpc-user-agent"):
                if not isinstance(grpc["grpc-user-agent"], str):
                    raise ValueError(f"Egern {kind} gRPC user agent must be a string")
                transport["user_agent"] = grpc["grpc-user-agent"]
        elif network == "ws":
            ws = node.get("ws-opts", {})
            if not isinstance(ws, dict) or set(ws) - {"path", "headers"}:
                raise ValueError("Egern VLESS WebSocket options are unsupported")
            transport = {"path": ws.get("path", "/"), "headers": ws.get("headers", {})}
            transport_kind = "wss" if tls else "ws"
        elif tls:
            transport_kind, transport = "tls", {}
        else:
            transport_kind, transport = None, {}
        if tls:
            if node.get("servername"):
                transport["sni"] = node["servername"]
            if node.get("skip-cert-verify"):
                transport["skip_tls_verify"] = True
            if node.get("fingerprint_sha256"):
                _validate_egern_fingerprint(node["fingerprint_sha256"], kind)
                transport["fingerprint_sha256"] = node["fingerprint_sha256"]
            if reality:
                if node.get("skip-cert-verify"):
                    raise ValueError("Egern Reality does not preserve skip-cert-verify")
                transport.pop("fingerprint_sha256", None)
                transport["reality"] = {"public_key": reality["public-key"], **({"short_id": reality["short-id"]} if reality.get("short-id") else {})}
        elif node.get("servername") or node.get("skip-cert-verify") or node.get("fingerprint_sha256") or reality:
            raise ValueError("Egern VLESS TLS options require TLS")
        if transport_kind:
            item["transport"] = {transport_kind: transport}
        nodes.append({kind: item})
    names = [p["name"] for p in proxies if not p.get("_chain_internal")]
    if not names:
        raise ValueError("Egern output requires at least one node")
    policy_groups = []
    def add(name, mode, members, health=None):
        value = {"name": name, "policies": list(dict.fromkeys(members))}
        if mode in {"url-test", "fallback"}:
            value.update(interval=health["interval"] if health else 300, latency_test_url=health["url"] if health else "https://www.gstatic.com/generate_204")
            if mode == "url-test":
                value["tolerance"] = health["tolerance"] if health else 50
        if mode == "load-balance":
            value["algorithm"] = "hash"
        group_type = {"url-test": "auto_test", "fallback": "fallback", "load-balance": "load_balance"}.get(mode, "select")
        policy_groups.append({group_type: value})
    add("自动选择", "url-test", [*names, *(g["name"] for g in chain_groups)])
    add("节点选择", "select", ["自动选择", *policy["regions"], *groups.keys(), *(c["name"] for c in normalize_proxy_chains(source.get("_proxy_chains")) if c["enabled"]), "DIRECT"])
    add(FINAL_GROUP, "select", ["节点选择", "DIRECT"])
    for name, group in groups.items():
        add(name, group["mode"], group["members"])
    for group in chain_groups:
        add(group["name"], group["health_check"]["mode"], group["members"], group["health_check"])
    for name, pattern in GROUPS:
        if name in policy["regions"]:
            add(name, policy["region_mode"], [n for n in names if re.search(pattern, n)] or ["DIRECT"])
    for name, _, _ in _ordered_services(policy):
        if name in policy["services"]:
            add(name, policy["service_mode"], ["自动选择", "节点选择", *policy["service_node_groups"].get(name, []), *policy["regions"], "DIRECT"])
    policy_groups.extend(copy.deepcopy(policy["egern_policy_groups"]))
    rules = []
    for rule in reversed(clash_rules):
        kinds = {"DOMAIN": "domain", "DOMAIN-SUFFIX": "domain_suffix", "DOMAIN-KEYWORD": "domain_keyword", "IP-CIDR": "ip_cidr", "IP-CIDR6": "ip_cidr6", "GEOIP": "geoip"}
        kind = kinds.get(rule.get("type"))
        if kind is None:
            raise ValueError("Egern output contains an unsupported Clash rule type")
        match = rule["value"]
        if kind == "geoip":
            if not isinstance(match, str) or not re.fullmatch(r"[A-Za-z]{2}", match):
                raise ValueError("Egern GEOIP requires a two-letter country code; Clash categories cannot be converted")
            match = match.upper()
        value = {"match": match, "policy": rule["outbound"]}
        if kind in {"ip_cidr", "ip_cidr6", "geoip"}:
            value["no_resolve"] = True
        rules.append({kind: value})
    for rule_set in policy["egern_rule_sets"]:
        rules.append({"rule_set": {"match": rule_set["url"], "policy": rule_set["outbound"], "update_interval": rule_set["update_interval"]}})
    for rule in policy["egern_rules"]:
        value = {"match": rule["match"], "policy": rule["policy"]}
        for field in ("name", "no_resolve", "disabled"):
            if field in rule:
                value[field] = rule[field]
        rules.append({rule["type"]: value})
    for rule in _static_rules(source):
        kind = rule["type"]
        if kind == "ip_cidr" and ipaddress.ip_network(rule["value"], strict=False).version == 6:
            kind = "ip_cidr6"
        value = {"match": rule["value"], "policy": rule["outbound"]}
        if kind in {"ip_cidr", "ip_cidr6"}:
            value["no_resolve"] = True
        rules.append({kind: value})
    for name, domains, _ in _ordered_services(policy):
        if name in policy["services"]:
            rules.extend({"domain_suffix": {"match": domain, "policy": name}} for domain in domains)
    if policy["include_c_trader"]:
        add("cTrader插件算法", policy["region_mode"], ["自动选择", "节点选择", *policy["regions"], "DIRECT"])
        rules.extend({"domain": {"match": domain, "policy": "DIRECT"}} for domain in CTRADER_DIRECT_DOMAINS)
        rules.extend({"domain": {"match": domain, "policy": "cTrader插件算法"}} for domain in CTRADER_PLUGIN_DOMAINS)
    if policy["include_mt5"]:
        add(PEPPERSTONE_MT5_GROUP, "select", ["DIRECT", "自动选择", "节点选择", *policy["regions"]])
        rules.extend({"domain": {"match": domain, "policy": PEPPERSTONE_MT5_GROUP}} for domain in PEPPERSTONE_MT5_DOMAINS)
    if policy["egern_geo_preset"] == "cn_ip":
        rules.append({"geoip": {"match": "CN", "policy": "DIRECT", "no_resolve": True}})
    rules.append({"default": {"policy": FINAL_GROUP}})
    all_names = [next(iter(n.values()))["name"] for n in nodes]
    known = {"DIRECT", "REJECT", *all_names, *(next(iter(g.values()))["name"] for g in policy_groups)}
    group_names = [next(iter(g.values()))["name"] for g in policy_groups]
    if len(known) != len(all_names) + len(group_names) + 2:
        raise ValueError("Egern node or policy group names conflict")
    for node in nodes:
        previous = next(iter(node.values())).get("prev_hop")
        if previous and previous not in known:
            raise ValueError("Egern node references a missing previous hop")
    for group in policy_groups:
        group_type, group_value = next(iter(group.items()))
        if any(member not in known for member in group_value.get("policies", [])):
            raise ValueError("Egern policy group references a missing node or group")
        if group_type == "conditional":
            policies = [group_value.get("default_policy", "")]
            policies.extend(next(iter(rule.values()))["policy"] for rule in group_value["rules"])
            if any(policy_name not in known for policy_name in policies):
                raise ValueError("Egern conditional policy group references a missing policy")
    for field in ("default_subscription_group", "default_proxy_group"):
        default_group = policy["egern_settings"].get(field)
        if default_group and default_group not in known:
            raise ValueError(f"Egern {field} references a missing policy group")
    for rule in rules:
        if next(iter(rule.values()))["policy"] not in known:
            raise ValueError("Egern rule references a disabled or missing policy")
    result = copy.deepcopy(policy["egern_settings"])
    result.update({"proxies": nodes, "policy_groups": policy_groups, "rules": rules})
    if policy["egern_modules"]:
        result["modules"] = copy.deepcopy(policy["egern_modules"])
    if policy["egern_url_rewrites"]:
        result["url_rewrites"] = copy.deepcopy(policy["egern_url_rewrites"])
    if policy["egern_dns_preset"] == "split" and "dns" not in policy["egern_settings"]:
        result["dns"] = {
            "bootstrap": ["223.5.5.5", "119.29.29.29"],
            "proxy_nameservers": ["223.5.5.5", "119.29.29.29"],
            "upstreams": {"domestic": ["223.5.5.5", "119.29.29.29"], "remote": ["https://1.1.1.1/dns-query"]},
            "forward": [{"domain_suffix": {"match": "cn", "value": "domestic"}}, {"domain_wildcard": {"match": "*", "value": "remote"}}],
        }
        result["rules"][0:0] = [
            {"ip_cidr": {"match": "1.1.1.1/32", "policy": "自动选择", "no_resolve": True}},
            {"ip_cidr": {"match": "223.5.5.5/32", "policy": "DIRECT", "no_resolve": True}},
            {"ip_cidr": {"match": "119.29.29.29/32", "policy": "DIRECT", "no_resolve": True}},
        ]
    return result


def build_plain_json(source: dict) -> dict:
    """Return a producer-neutral JSON view of normalized proxy entries."""
    if any(chain["enabled"] for chain in normalize_proxy_chains(source.get("_proxy_chains"))):
        raise ValueError("Plain JSON does not support ConfigHarbor proxy chains; use Clash.Meta or sing-box")
    proxies = []
    for proxy in normalize_proxies(source):
        item = copy.deepcopy(proxy)
        item.pop("_node_id", None)
        proxies.append(item)
    result = {
        "format": "ConfigHarbor Plain JSON",
        "version": 1,
        "proxies": proxies,
    }
    if source.get("_rule_providers"):
        result["rule_providers"] = copy.deepcopy(source["_rule_providers"])
    if source.get("_static_rules"):
        result["static_rules"] = copy.deepcopy(source["_static_rules"])
    if source.get("_clash_rules"):
        result["clash_rules"] = copy.deepcopy(source["_clash_rules"])
    if source.get("_singbox_rules"):
        result["singbox_rules"] = copy.deepcopy(source["_singbox_rules"])
    if source.get("_clash_rule_providers"):
        result["clash_rule_providers"] = copy.deepcopy(source["_clash_rule_providers"])
    if source.get("_singbox_rule_providers"):
        result["singbox_rule_providers"] = copy.deepcopy(source["_singbox_rule_providers"])
    if source.get("_rule_policy"):
        result["rule_policy"] = copy.deepcopy(source["_rule_policy"])
    return result


CCOREBOX_SUPPORTED_PROTOCOLS = {
    "vless", "vmess", "trojan", "ss", "shadowsocks", "hysteria2", "tuic", "anytls",
    "trusttunnel", "minewire", "openvpn",
}


def _ccorebox_tls(proxy: dict, outbound: dict, mandatory: bool = False) -> None:
    tls_value = proxy.get("tls")
    tls_options = tls_value if isinstance(tls_value, dict) else {}
    reality = proxy.get("reality-opts") or proxy.get("reality") or {}
    public_key = reality.get("public-key") or reality.get("public_key")
    if public_key:
        fingerprint = proxy.get("client-fingerprint") or proxy.get("client_fingerprint")
        if not fingerprint:
            raise ValueError("CcoreBox Reality 节点缺少 client fingerprint")
        outbound["security"] = "reality"
        outbound["client_fingerprint"] = str(fingerprint)
        server_name = proxy.get("servername") or proxy.get("sni") or proxy.get("server_name") or proxy.get("server")
        if server_name:
            outbound["server_name"] = str(server_name)
        outbound["reality"] = {"public_key": str(public_key)}
        short_id = reality.get("short-id") or reality.get("short_id")
        if short_id:
            outbound["reality"]["short_id"] = str(short_id)
        return
    if not (tls_value or mandatory or proxy.get("servername") or proxy.get("sni")):
        return
    outbound["tls"] = True
    server_name = (tls_options.get("server_name") or proxy.get("servername") or proxy.get("sni") or proxy.get("server_name") or proxy.get("server"))
    if server_name:
        outbound["server_name"] = str(server_name)
    insecure = tls_options.get("insecure", proxy.get("skip-cert-verify", proxy.get("insecure", False)))
    if insecure:
        outbound["insecure"] = True
    alpn = tls_options.get("alpn") or proxy.get("alpn")
    if alpn:
        outbound["alpn"] = list(alpn) if isinstance(alpn, list) else [str(item).strip() for item in str(alpn).split(",") if str(item).strip()]
    fingerprint = proxy.get("client-fingerprint") or proxy.get("client_fingerprint")
    if fingerprint:
        outbound["client_fingerprint"] = str(fingerprint)


def _ccorebox_transport(proxy: dict, outbound: dict) -> None:
    network = str(proxy.get("network", "tcp")).lower()
    if network in {"", "tcp", "raw", "original"}:
        return
    if network == "ws":
        options = proxy.get("ws-opts") or {}
        websocket = {"path": options.get("path", "/")}
        host = (options.get("headers") or {}).get("Host")
        if host:
            websocket["host"] = host
        if options.get("max-early-data"):
            websocket["max_early_data"] = int(options["max-early-data"])
            websocket["early_data_header_name"] = options.get("early-data-header-name", "Sec-WebSocket-Protocol")
        outbound["transport"] = {"type": "websocket", "websocket": websocket}
    elif network == "grpc":
        options = proxy.get("grpc-opts") or {}
        outbound["transport"] = {"type": "grpc", "grpc": {"service_name": options.get("grpc-service-name", "")}}
    elif network in {"httpupgrade", "http-upgrade"}:
        options = proxy.get("http-upgrade-opts") or proxy.get("httpupgrade-opts") or {}
        outbound["transport"] = {"type": "httpupgrade", "httpupgrade": {"path": options.get("path", "/"), "host": options.get("host", "")}}
    elif network in {"xhttp", "splithttp", "split-http"}:
        options = proxy.get("xhttp-opts") or {}
        outbound["transport"] = {"type": "xhttp", "xhttp": copy.deepcopy(options)}
    else:
        raise ValueError(f"CcoreBox 不支持传输层: {network}")


def _ccorebox_outbound(proxy: dict) -> dict:
    kind = str(proxy.get("type", "")).lower()
    if kind not in CCOREBOX_SUPPORTED_PROTOCOLS:
        raise ValueError(f"CcoreBox 不支持协议: {kind or 'unknown'}")
    canonical_kind = "shadowsocks" if kind == "ss" else kind
    if kind == "openvpn":
        options = proxy.get("openvpn")
        remotes = options.get("remotes") if isinstance(options, dict) else None
        if not isinstance(remotes, list) or not remotes or any(
            not isinstance(remote, dict) or not remote.get("host") or not 1 <= int(remote.get("port", 0) or 0) <= 65535
            for remote in remotes
        ):
            raise ValueError("CcoreBox OpenVPN 节点缺少有效 remotes")
        return {"tag": str(proxy.get("name", "OpenVPN")), "type": "openvpn", "openvpn": copy.deepcopy(options)}
    server = str(proxy.get("server", "")).strip()
    port = int(proxy.get("port", proxy.get("server_port", 0)) or 0)
    if not server or port not in range(1, 65536):
        raise ValueError("CcoreBox 节点服务器或端口无效")
    outbound = {"tag": str(proxy.get("name", "节点")), "type": canonical_kind, "server": server, "port": port}
    if kind == "vless":
        outbound["uuid"] = str(proxy.get("uuid", ""))
        if not outbound["uuid"]:
            raise ValueError("CcoreBox VLESS 节点缺少 UUID")
        if proxy.get("flow"):
            outbound["flow"] = proxy["flow"]
        _ccorebox_tls(proxy, outbound)
        _ccorebox_transport(proxy, outbound)
    elif kind == "vmess":
        outbound["uuid"] = str(proxy.get("uuid", ""))
        outbound["security"] = str(proxy.get("cipher", proxy.get("scy", "auto")))
        outbound["alter_id"] = int(proxy.get("alterId", proxy.get("alter_id", 0)) or 0)
        _ccorebox_tls(proxy, outbound)
        _ccorebox_transport(proxy, outbound)
    elif kind == "trojan":
        outbound["password"] = str(proxy.get("password", ""))
        _ccorebox_tls(proxy, outbound, mandatory=True)
        _ccorebox_transport(proxy, outbound)
    elif kind in {"ss", "shadowsocks"}:
        outbound["method"] = str(proxy.get("cipher", proxy.get("method", "")))
        outbound["password"] = str(proxy.get("password", ""))
    elif kind == "hysteria2":
        outbound["password"] = str(proxy.get("password", ""))
        if proxy.get("username"):
            outbound["username"] = str(proxy["username"])
        _ccorebox_tls(proxy, outbound, mandatory=True)
        options = proxy.get("hysteria2") or {}
        if options:
            outbound["hysteria2"] = copy.deepcopy(options)
    elif kind == "tuic":
        outbound["uuid"] = str(proxy.get("uuid", ""))
        outbound["password"] = str(proxy.get("password", ""))
        _ccorebox_tls(proxy, outbound, mandatory=True)
    elif kind == "anytls":
        outbound["password"] = str(proxy.get("password", ""))
        _ccorebox_tls(proxy, outbound, mandatory=True)
    elif kind == "trusttunnel":
        outbound["server_addresses"] = [f"{server}:{port}"]
        outbound["username"] = str(proxy.get("username", ""))
        outbound["password"] = str(proxy.get("password", ""))
        options = proxy.get("trusttunnel") or {}
        transport = str(options.get("transport", "http2")).lower()
        if transport not in {"http2", "http3"}:
            raise ValueError("CcoreBox TrustTunnel transport must be http2 or http3")
        outbound["transport"] = {"type": transport}
        trust_options = {key: options[key] for key in ("client_random", "anti_dpi") if key in options and options[key] not in ("", False, None)}
        if trust_options:
            outbound["trusttunnel"] = trust_options
    elif kind == "minewire":
        outbound["password"] = str(proxy.get("password", ""))
        options = proxy.get("minewire") or {}
        mode = str(options.get("mode", "fast")).lower()
        if mode not in {"fast", "realistic"}:
            raise ValueError("CcoreBox Minewire mode must be fast or realistic")
        outbound["minewire"] = {"mode": mode}
        for field in ("realistic_bandwidth_kb", "realistic_burst_kb"):
            if field in options:
                value = int(options[field])
                if value <= 0:
                    raise ValueError(f"CcoreBox Minewire {field} must be positive")
                outbound["minewire"][field] = value
    for field, label in (("uuid", "UUID"), ("password", "密码"), ("method", "加密方法")):
        if field in outbound and not str(outbound[field]).strip():
            raise ValueError(f"CcoreBox {kind} 节点缺少{label}")
    return outbound


def build_ccorebox(source: dict) -> dict:
    """Return the canonical c-panel.ccorebox/v1 node subscription document."""
    if any(chain["enabled"] for chain in normalize_proxy_chains(source.get("_proxy_chains"))):
        raise ValueError("CcoreBox subscriptions do not support ConfigHarbor proxy chains yet; use Clash.Meta or sing-box")
    if source.get("_clash_rules") or source.get("_singbox_rules"):
        raise ValueError("CcoreBox subscriptions do not support engine-specific rules; use Clash.Meta or sing-box")
    if _rule_providers(source) or _has_engine_rule_providers(source):
        raise ValueError("CcoreBox subscriptions do not support external rule providers; use Clash.Meta or sing-box")
    nodes = []
    for proxy in normalize_proxies(source):
        outbound = _ccorebox_outbound(proxy)
        nodes.append({"display_name": str(proxy.get("name", outbound["tag"])), "protocol": outbound["type"], "outbound": outbound})
    if not nodes:
        raise ValueError("subscription returned no CcoreBox-compatible proxies")
    return {
        "schema": "c-panel.ccorebox/v1",
        "version": 1,
        "display_name": str(source.get("_display_name", "ConfigHarbor")),
        "generated_by": "ConfigHarbor",
        "nodes": nodes,
    }


def _rule_providers(source: dict, engine: str | None = None) -> list[dict]:
    providers = source.get("_rule_providers") or []
    if not isinstance(providers, list):
        raise ValueError("rule providers must be a list")
    result = [copy.deepcopy(item) for item in providers]
    if engine:
        specific = source.get(f"_{engine}_rule_providers") or []
        if not isinstance(specific, list):
            raise ValueError(f"{engine} rule providers must be a list")
        result.extend(copy.deepcopy(item) for item in specific)
    names = [str(item.get("name", "")) for item in result if isinstance(item, dict)]
    if len(names) != len(result) or len(names) != len(set(names)):
        raise ValueError(f"{engine or 'generic'} rule provider names must be unique")
    return result


def _has_engine_rule_providers(source: dict) -> bool:
    return bool(source.get("_clash_rule_providers") or source.get("_singbox_rule_providers"))


def _static_rules(source: dict) -> list[dict]:
    rules = source.get("_static_rules") or []
    if not isinstance(rules, list):
        raise ValueError("static rules must be a list")
    return [copy.deepcopy(item) for item in rules]


def _engine_rules(source: dict, engine: str) -> list[dict]:
    rules = source.get(f"_{engine}_rules") or []
    if not isinstance(rules, list):
        raise ValueError(f"{engine} rules must be a list")
    return [copy.deepcopy(item) for item in rules]


def _rule_policy(source: dict) -> dict:
    return normalize_rule_policy(source.get("_rule_policy"))


def _rule_group_mode(mode: str) -> str:
    return mode


def _mihomo_group_options(mode: str) -> dict:
    if mode == "select":
        return {}
    options = {"url": "https://www.gstatic.com/generate_204", "interval": 300, "tolerance": 50}
    if mode == "load-balance":
        options["strategy"] = "consistent-hashing"
    return options


def _resolved_custom_node_groups(proxies: list[dict], policy: dict) -> dict[str, dict]:
    reserved = {name.casefold() for name in RESERVED_GROUP_NAMES}
    reserved.update(str(proxy.get("name", "")).casefold() for proxy in proxies)
    resolved = {}
    for group in policy["custom_node_groups"]:
        name = group["name"]
        normalized_name = name.casefold()
        if normalized_name in reserved:
            raise ValueError(f"custom node group name conflicts with an existing group or node: {name}")
        reserved.add(normalized_name)
        selected = set(group["node_ids"])
        members = [
            str(proxy.get("name", "")) for proxy in proxies
            if not proxy.get("_chain_generated")
            and (proxy.get("_node_id") or node_fingerprint(proxy)) in selected
        ]
        if members:
            resolved[name] = {"mode": group["mode"], "members": list(dict.fromkeys(members))}
    return resolved


def _apply_clash_rule_policy(config: dict, policy: dict) -> dict:
    selected = set(policy["services"])
    selected_regions = set(policy["regions"])
    service_names = set(SERVICE_NAMES)
    groups = []
    for group in config.get("proxy-groups", []):
        name = group.get("name")
        if name in REGION_NAMES and name not in selected_regions:
            continue
        if name in service_names and name not in selected:
            continue
        if name == "cTrader插件算法" and not policy["include_c_trader"]:
            continue
        if name == PEPPERSTONE_MT5_GROUP and not policy["include_mt5"]:
            continue
        if name == "节点选择":
            group["proxies"] = [item for item in group.get("proxies", []) if item not in REGION_NAMES or item in selected_regions]
        elif name in service_names or name == "cTrader插件算法":
            group["proxies"] = [item for item in group.get("proxies", []) if item not in REGION_NAMES or item in selected_regions]
        groups.append(group)
    config["proxy-groups"] = groups
    rules = []
    for rule in config.get("rules", []):
        if rule.startswith("GEOSITE,category-ads-all") and not policy["include_ads"]:
            continue
        if rule.startswith("GEOSITE,cn,") or rule.startswith("GEOIP,CN,") or rule.startswith("GEOSITE,geolocation-!cn,"):
            if not policy["include_geo"]:
                continue
        parts = rule.split(",")
        target = parts[1] if parts[0] == "MATCH" and len(parts) > 1 else parts[2] if len(parts) > 2 else ""
        if target in service_names and target not in selected:
            continue
        if target == "cTrader插件算法" and not policy["include_c_trader"]:
            continue
        if target == PEPPERSTONE_MT5_GROUP and not policy["include_mt5"]:
            continue
        rules.append(rule)
    config["rules"] = rules
    return config


def _apply_singbox_rule_policy(config: dict, policy: dict) -> dict:
    selected = set(policy["services"])
    selected_regions = set(policy["regions"])
    service_names = set(SERVICE_NAMES)
    config["outbounds"] = [item for item in config.get("outbounds", []) if not (item.get("tag") in REGION_NAMES and item.get("tag") not in selected_regions) and not (item.get("tag") in service_names and item.get("tag") not in selected) and not (item.get("tag") == "cTrader插件算法" and not policy["include_c_trader"]) and not (item.get("tag") == PEPPERSTONE_MT5_GROUP and not policy["include_mt5"])]
    for item in config["outbounds"]:
        if item.get("type") in {"selector", "urltest"}:
            item["outbounds"] = [target for target in item.get("outbounds", []) if target not in REGION_NAMES or target in selected_regions]
        tag = item.get("tag")
        if tag in REGION_NAMES and policy["region_mode"] == "url-test":
            item["type"] = "urltest"
            item.update({"url": "https://www.gstatic.com/generate_204", "interval": "5m", "tolerance": 50})
        elif tag in service_names and tag not in DOMESTIC_FINANCE_SERVICE_NAMES and policy["service_mode"] == "url-test":
            item["type"] = "urltest"
            item.update({"url": "https://www.gstatic.com/generate_204", "interval": "5m", "tolerance": 50})
        elif tag == "cTrader插件算法" and policy["region_mode"] == "url-test":
            item["type"] = "urltest"
            item.update({"url": "https://www.gstatic.com/generate_204", "interval": "5m", "tolerance": 50})
    rules = []
    for rule in config.get("route", {}).get("rules", []):
        target = rule.get("outbound")
        if target in service_names and target not in selected:
            continue
        if target == "cTrader插件算法" and not policy["include_c_trader"]:
            continue
        if target == PEPPERSTONE_MT5_GROUP and not policy["include_mt5"]:
            continue
        rules.append(rule)
    config["route"]["rules"] = rules
    return config


V2RAY_SUPPORTED_PROTOCOLS = {"vless", "vmess", "trojan", "ss", "http", "socks"}


def _v2ray_tag(index: int, name: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")
    return f"proxy-{index}" + (f"-{safe}" if safe else "")


def _v2ray_stream(proxy: dict) -> dict:
    network = str(proxy.get("network") or "tcp").lower()
    stream: dict = {"network": network}
    tls_enabled = bool(proxy.get("tls"))
    reality = proxy.get("reality-opts") or {}
    if reality.get("public-key"):
        stream["security"] = "reality"
        stream["realitySettings"] = {
            "show": False,
            "fingerprint": proxy.get("client-fingerprint") or "chrome",
            "serverName": proxy.get("servername") or proxy.get("server"),
            "publicKey": reality["public-key"],
            "shortId": reality.get("short-id", ""),
        }
    elif tls_enabled:
        stream["security"] = "tls"
        stream["tlsSettings"] = {
            "serverName": proxy.get("servername") or proxy.get("sni") or proxy.get("server"),
            "allowInsecure": bool(proxy.get("skip-cert-verify", False)),
        }
        if proxy.get("alpn"):
            stream["tlsSettings"]["alpn"] = proxy["alpn"]
    else:
        stream["security"] = "none"
    if network == "ws":
        options = proxy.get("ws-opts") or {}
        ws = {"path": options.get("path", "/")}
        headers = options.get("headers") or {}
        if headers:
            ws["headers"] = headers
        stream["wsSettings"] = ws
    elif network == "grpc":
        options = proxy.get("grpc-opts") or {}
        stream["grpcSettings"] = {"serviceName": options.get("grpc-service-name", "")}
    elif network == "http":
        options = proxy.get("http-opts") or {}
        paths = options.get("path", ["/"])
        stream["httpSettings"] = {
            "path": paths[0] if isinstance(paths, list) else paths,
            "host": options.get("host", []),
        }
    return stream


def _v2ray_outbound(proxy: dict, index: int) -> dict:
    kind = proxy.get("type")
    if kind not in V2RAY_SUPPORTED_PROTOCOLS:
        raise ValueError(f"unsupported protocol for V2Ray JSON: {kind}")
    tag = _v2ray_tag(index, str(proxy.get("name", f"节点-{index}")))
    address = proxy["server"]
    port = int(proxy.get("port", proxy.get("server_port")))
    if kind == "vless":
        user = {"id": proxy["uuid"], "encryption": proxy.get("encryption", "none")}
        if proxy.get("flow"):
            user["flow"] = proxy["flow"]
        return {"tag": tag, "protocol": "vless", "settings": {"vnext": [{"address": address, "port": port, "users": [user]}]}, "streamSettings": _v2ray_stream(proxy)}
    if kind == "vmess":
        user = {
            "id": proxy["uuid"],
            "alterId": int(proxy.get("alterId", proxy.get("alter_id", 0)) or 0),
            "security": proxy.get("cipher", "auto"),
        }
        return {"tag": tag, "protocol": "vmess", "settings": {"vnext": [{"address": address, "port": port, "users": [user]}]}, "streamSettings": _v2ray_stream(proxy)}
    if kind == "trojan":
        return {"tag": tag, "protocol": "trojan", "settings": {"servers": [{"address": address, "port": port, "password": proxy["password"]}]}, "streamSettings": _v2ray_stream({**proxy, "tls": True})}
    if kind == "ss":
        if proxy.get("plugin") or proxy.get("plugin-opts"):
            raise ValueError("V2Ray Shadowsocks plugin mapping is not supported")
        return {"tag": tag, "protocol": "shadowsocks", "settings": {"servers": [{"address": address, "port": port, "method": proxy["cipher"], "password": proxy["password"], "ota": False}]}}
    if kind == "http":
        server = {"address": address, "port": port}
        if proxy.get("username") or proxy.get("password"):
            server["users"] = [{"user": proxy.get("username", ""), "pass": proxy.get("password", "")}]
        outbound = {"tag": tag, "protocol": "http", "settings": {"servers": [server]}}
        if proxy.get("tls"):
            outbound["streamSettings"] = _v2ray_stream(proxy)
        return outbound
    server = {"address": address, "port": port}
    if proxy.get("username") or proxy.get("password"):
        server["users"] = [{"user": proxy.get("username", ""), "pass": proxy.get("password", "")}]
    return {"tag": tag, "protocol": "socks", "settings": {"servers": [server]}}


def build_v2ray(source: dict) -> dict:
    """Build a conservative V2Ray JSON config for protocols it can express."""
    if any(chain["enabled"] for chain in normalize_proxy_chains(source.get("_proxy_chains"))):
        raise ValueError("V2Ray JSON does not support ConfigHarbor proxy chains; use Clash.Meta or sing-box")
    if _rule_providers(source) or _has_engine_rule_providers(source):
        raise ValueError("V2Ray JSON does not support external rule providers; use Clash.Meta or sing-box")
    if _static_rules(source):
        raise ValueError("V2Ray JSON does not support ConfigHarbor static rules; use Clash.Meta or sing-box")
    if _engine_rules(source, "clash") or _engine_rules(source, "singbox"):
        raise ValueError("V2Ray JSON does not support engine-specific rules; use Clash.Meta or sing-box")
    if _rule_policy(source)["preset"] != "full":
        raise ValueError("V2Ray JSON does not support custom rule presets; use Clash.Meta or sing-box")
    proxies = normalize_proxies(source)
    if not proxies:
        raise ValueError("subscription returned no proxies")
    outbounds = [_v2ray_outbound(proxy, index) for index, proxy in enumerate(proxies, 1)]
    first_tag = outbounds[0]["tag"]
    outbounds.extend([
        {"tag": "direct", "protocol": "freedom"},
        {"tag": "block", "protocol": "blackhole"},
    ])
    return {
        "log": {"loglevel": "warning"},
        "inbounds": [{
            "tag": "socks-in",
            "listen": "127.0.0.1",
            "port": 7890,
            "protocol": "socks",
            "settings": {"auth": "noauth", "udp": True},
            "sniffing": {"enabled": True, "destOverride": ["http", "tls", "quic"]},
        }],
        "outbounds": outbounds,
        "routing": {
            "domainStrategy": "AsIs",
            "rules": [
                {"type": "field", "domain": ["geosite:category-ads-all"], "outboundTag": "block"},
                {"type": "field", "ip": ["geoip:private"], "outboundTag": "direct"},
                {"type": "field", "network": "tcp,udp", "outboundTag": first_tag},
            ],
        },
    }


def _singbox_tls(proxy: dict) -> dict | None:
    if not proxy.get("tls"):
        return None
    tls = {
        "enabled": True,
        "server_name": proxy.get("servername") or proxy.get("sni") or proxy.get("server_name") or proxy.get("server"),
        "insecure": bool(proxy.get("skip-cert-verify", False)),
    }
    alpn = proxy.get("alpn")
    if alpn:
        values = list(alpn) if isinstance(alpn, list) else [str(item).strip() for item in str(alpn).split(",") if str(item).strip()]
        if str(proxy.get("network", "")).lower() == "ws":
            values = [item for item in values if item == "http/1.1"] or ["http/1.1"]
        tls["alpn"] = values
    fingerprint = proxy.get("client-fingerprint") or proxy.get("client_fingerprint") or proxy.get("fingerprint")
    if fingerprint:
        tls["utls"] = {"enabled": True, "fingerprint": fingerprint}
    reality = proxy.get("reality-opts") or {}
    if reality.get("public-key"):
        tls["reality"] = {
            "enabled": True,
            "public_key": reality["public-key"],
            "short_id": reality.get("short-id", ""),
        }
    return tls


def _singbox_outbound(proxy: dict) -> dict:
    kind = proxy.get("type")
    tag = proxy["name"]
    common = {
        "tag": tag,
        "server": proxy["server"],
        "server_port": int(proxy.get("port", proxy.get("server_port"))),
    }
    if kind == "vless":
        outbound = {"type": "vless", **common, "uuid": proxy["uuid"]}
        if proxy.get("flow"):
            outbound["flow"] = proxy["flow"]
        tls = _singbox_tls(proxy)
        if tls:
            outbound["tls"] = tls
        ws = proxy.get("ws-opts")
        network = str(proxy.get("network", "tcp")).lower()
        if network == "ws" and ws:
            transport = {"type": "ws", "path": ws.get("path", "/")}
            headers = ws.get("headers") or {}
            if headers:
                transport["headers"] = headers
            if ws.get("max-early-data"):
                transport["max_early_data"] = int(ws["max-early-data"])
            if ws.get("early-data-header-name"):
                transport["early_data_header_name"] = ws["early-data-header-name"]
            outbound["transport"] = transport
        elif network == "grpc":
            grpc = proxy.get("grpc-opts") or {}
            outbound["transport"] = {"type": "grpc", "service_name": grpc.get("grpc-service-name", "")}
        elif network == "http":
            options = proxy.get("http-opts") or {}
            paths = options.get("path", ["/"])
            headers = options.get("headers") or {}
            host = headers.get("Host") or headers.get("host") or []
            outbound["transport"] = {
                "type": "http", "method": options.get("method", "GET"),
                "path": paths if isinstance(paths, list) else [paths],
                **({"host": host if isinstance(host, list) else [host]} if host else {}),
            }
        elif network in {"httpupgrade", "http-upgrade"}:
            options = proxy.get("http-upgrade-opts") or proxy.get("httpupgrade-opts") or {}
            outbound["transport"] = {"type": "httpupgrade", "path": options.get("path", "/"), "host": options.get("host", "")}
        elif network in {"xhttp", "splithttp", "split-http"}:
            options = proxy.get("xhttp-opts") or {}
            outbound["transport"] = {"type": "xhttp", **{key: options[key] for key in ("host", "path", "mode") if options.get(key)}}
        return outbound
    if kind == "vmess":
        outbound = {
            "type": "vmess",
            **common,
            "uuid": proxy["uuid"],
            "security": proxy.get("cipher", "auto"),
            "alter_id": int(proxy.get("alterId", proxy.get("alter_id", 0)) or 0),
        }
        tls = _singbox_tls(proxy)
        if tls:
            outbound["tls"] = tls
        ws = proxy.get("ws-opts")
        if proxy.get("network") == "ws" and ws:
            transport = {"type": "ws", "path": ws.get("path", "/")}
            headers = ws.get("headers") or {}
            if headers:
                transport["headers"] = headers
            outbound["transport"] = transport
        elif proxy.get("network") == "grpc":
            grpc = proxy.get("grpc-opts") or {}
            outbound["transport"] = {"type": "grpc", "service_name": grpc.get("grpc-service-name", "")}
        elif proxy.get("network") == "http":
            http = proxy.get("http-opts") or {}
            paths = http.get("path", ["/"])
            outbound["transport"] = {"type": "http", "method": http.get("method", "GET"), "path": paths[0] if isinstance(paths, list) else paths}
        return outbound
    if kind == "trojan":
        outbound = {"type": "trojan", **common, "password": proxy["password"]}
        tls = _singbox_tls({**proxy, "tls": True, "servername": proxy.get("sni")})
        if tls:
            outbound["tls"] = tls
        ws = proxy.get("ws-opts")
        if proxy.get("network") == "ws" and ws:
            transport = {"type": "ws", "path": ws.get("path", "/")}
            headers = ws.get("headers") or {}
            if headers:
                transport["headers"] = headers
            outbound["transport"] = transport
        elif proxy.get("network") == "grpc":
            grpc = proxy.get("grpc-opts") or {}
            outbound["transport"] = {"type": "grpc", "service_name": grpc.get("grpc-service-name", "")}
        return outbound
    if kind == "tuic":
        outbound = {
            "type": "tuic",
            **common,
            "uuid": proxy["uuid"],
            "password": proxy["password"],
            "congestion_control": proxy.get("congestion_control") or "bbr",
            "udp_relay_mode": proxy.get("udp_relay_mode") or "native",
        }
        if "zero_rtt" in proxy:
            outbound["zero_rtt_handshake"] = proxy["zero_rtt"]
        tls = _singbox_tls({**proxy, "tls": True, "servername": proxy.get("sni")})
        if tls:
            outbound["tls"] = tls
        return outbound
    if kind == "hysteria":
        outbound = {"type": "hysteria", **common}
        for source, target in (("auth-str", "auth_str"),
                               ("up", "up_mbps"), ("down", "down_mbps"),
                               ("recv-window-conn", "recv_window_conn"), ("recv-window", "recv_window")):
            if proxy.get(source) not in (None, ""):
                value = proxy[source]
                outbound[target] = int(value) if target in {"up_mbps", "down_mbps", "recv_window_conn", "recv_window"} else value
        obfs_type = str(proxy.get("obfs", "")).strip()
        obfs_password = str(proxy.get("obfs-password", ""))
        if obfs_type or obfs_password:
            if not obfs_type or not obfs_password:
                raise ValueError("Hysteria obfuscation type and password must both be provided")
            outbound["obfs"] = {"type": obfs_type, "password": obfs_password}
        if proxy.get("protocol") and proxy["protocol"].lower() not in {"udp", "tcp"}:
            raise ValueError("sing-box does not support this Hysteria protocol override")
        tls = _singbox_tls({**proxy, "tls": True, "servername": proxy.get("sni")})
        if tls:
            outbound["tls"] = tls
        if proxy.get("disable-mtu-discovery"):
            outbound["disable_mtu_discovery"] = True
        return outbound
    if kind == "anytls":
        outbound = {"type": "anytls", **common, "password": proxy["password"]}
        tls_value = proxy.get("tls")
        if isinstance(tls_value, dict):
            tls = copy.deepcopy(tls_value)
            tls.setdefault("enabled", True)
        else:
            tls = _singbox_tls({**proxy, "tls": True, "servername": proxy.get("sni")})
        if tls:
            outbound["tls"] = tls
        interval = proxy.get("idle-session-check-interval", proxy.get("idle_session_check_interval"))
        timeout = proxy.get("idle-session-timeout", proxy.get("idle_session_timeout"))
        minimum = proxy.get("min-idle-session", proxy.get("min_idle_session"))
        if interval is not None:
            outbound["idle_session_check_interval"] = f"{interval}s" if isinstance(interval, (int, float)) else str(interval)
        if timeout is not None:
            outbound["idle_session_timeout"] = f"{timeout}s" if isinstance(timeout, (int, float)) else str(timeout)
        if minimum is not None:
            outbound["min_idle_session"] = int(minimum)
        return outbound
    if kind == "http":
        outbound = {"type": "http", **common}
        if proxy.get("username"):
            outbound["username"] = proxy["username"]
        if proxy.get("password"):
            outbound["password"] = proxy["password"]
        if proxy.get("tls"):
            outbound["tls"] = _singbox_tls(proxy)
        return outbound
    if kind == "socks":
        outbound = {"type": "socks", **common, "version": proxy.get("version", "5")}
        if proxy.get("username"):
            outbound["username"] = proxy["username"]
        if proxy.get("password"):
            outbound["password"] = proxy["password"]
        return outbound
    if kind == "wireguard":
        raise ValueError("WireGuard is supported by Clash.Meta and Plain JSON; sing-box 1.14 requires endpoint migration and is not emitted here")
    if kind == "ss":
        if proxy.get("plugin") or proxy.get("plugin-opts"):
            raise ValueError("sing-box Shadowsocks plugin mapping is not supported")
        return {
            "type": "shadowsocks",
            **common,
            "method": proxy["cipher"],
            "password": proxy["password"],
        }
    if kind == "hysteria2":
        outbound = {
            "type": "hysteria2",
            **common,
            "password": proxy["password"],
        }
        tls = _singbox_tls({**proxy, "tls": True, "servername": proxy.get("sni")})
        if tls:
            outbound["tls"] = tls
        return outbound
    raise ValueError(f"unsupported protocol for sing-box: {kind}")


def _strip_chain_fields(outbound: dict) -> dict:
    return outbound


def _singbox_target(target: str, groups: set[str]) -> str:
    return {"DIRECT": "direct", "REJECT": "block"}.get(target, target if target in groups else "节点选择")


def _validate_singbox_tags(config: dict) -> None:
    tags = [item.get("tag") for item in config.get("outbounds", [])]
    duplicates = sorted({tag for tag in tags if tags.count(tag) > 1})
    if duplicates:
        raise ValueError(f"sing-box duplicate outbound tags: {', '.join(duplicates)}")
    known = set(tags)
    detours = {}
    for item in config.get("outbounds", []):
        detour = item.get("detour")
        if detour:
            if detour not in known:
                raise ValueError(f"sing-box outbound detour not found: {detour}")
            detours[item.get("tag")] = detour
        members = item.get("outbounds", [])
        if len(members) != len(set(members)):
            raise ValueError(f"sing-box duplicate outbound members: {item.get('tag')}")
        for target in members:
            if target not in known:
                raise ValueError(f"sing-box outbound reference not found: {target}")
    for start in detours:
        seen = set()
        current = start
        while current in detours:
            if current in seen:
                raise ValueError(f"sing-box outbound detour cycle: {start}")
            seen.add(current)
            current = detours[current]
    for rule in config.get("route", {}).get("rules", []):
        target = rule.get("outbound")
        if target is None and rule.get("action"):
            continue
        if target not in known:
            raise ValueError(f"sing-box route outbound not found: {target}")


def build_singbox(source: dict, tun: bool = False) -> dict:
    """Build a sing-box 1.10+ JSON-compatible configuration."""
    policy = _rule_policy(source)
    if policy["region_mode"] in {"load-balance", "fallback"} or policy["service_mode"] in {"load-balance", "fallback"}:
        raise ValueError("sing-box does not support ConfigHarbor load-balance or fallback group modes; use select or url-test")
    proxies = normalize_proxies(source)
    custom_node_groups = _resolved_custom_node_groups(proxies, policy)
    chain_groups = chain_strategy_groups(proxies)
    if any(group["health_check"]["mode"] in {"load-balance", "fallback"} for group in chain_groups):
        raise ValueError("sing-box does not support proxy chain load-balance or fallback modes; use url-test")
    if any(group["mode"] in {"load-balance", "fallback"} for group in custom_node_groups.values()):
        raise ValueError("sing-box does not support custom node group load-balance or fallback modes; use select or url-test")
    proxy_names = [proxy["name"] for proxy in proxies if not proxy.get("_chain_internal")] + [group["name"] for group in chain_groups]
    groups: dict[str, list[str]] = {}
    outbounds: list[dict] = []
    for proxy in proxies:
        outbound = _singbox_outbound(proxy)
        if proxy.get("_chain_detour"):
            outbound["detour"] = proxy["_chain_detour"]
        outbounds.append(outbound)

    # Region groups are manual selectors. Empty regions contain only direct so
    # the group remains valid without silently selecting another proxy group.
    region_tags: list[str] = []
    for name, pattern in GROUPS:
        members = [p["name"] for p in proxies if not p.get("_chain_internal") and re.search(pattern, p["name"])]
        groups[name] = members or ["direct"]
        region_tags.append(name)
        outbounds.append({"type": "selector", "tag": name, "outbounds": groups[name]})

    outbounds.extend([
        {"type": "urltest", "tag": "自动选择", "outbounds": proxy_names,
         "url": "https://www.gstatic.com/generate_204", "interval": "5m", "tolerance": 50},
        {"type": "selector", "tag": "节点选择", "outbounds": ["自动选择", *region_tags, *custom_node_groups.keys(), *[chain["name"] for chain in normalize_proxy_chains(source.get("_proxy_chains")) if chain["enabled"]], "direct"]},
        {"type": "selector", "tag": FINAL_GROUP, "outbounds": ["节点选择", "direct"]},
        {"type": "selector", "tag": "cTrader插件算法", "outbounds": ["自动选择", *REGION_NAMES, "direct"]},
        {"type": "selector", "tag": PEPPERSTONE_MT5_GROUP, "outbounds": ["direct", "自动选择", "节点选择", *REGION_NAMES]},
        {"type": "direct", "tag": "direct"},
        {"type": "block", "tag": "block"},
    ])
    groups.update({name: ["自动选择", "节点选择", *[group for group in policy["service_node_groups"].get(name, []) if group in custom_node_groups], *REGION_NAMES, "direct"] for name, _, _ in SERVICES})
    for name, _, _ in _ordered_services(policy):
        service_custom_groups = [group for group in policy["service_node_groups"].get(name, []) if group in custom_node_groups]
        valid = list(dict.fromkeys(
            item for item in groups[name] if item in {"自动选择", "节点选择", "direct", *region_tags, *service_custom_groups}
        ))
        if name in FINANCE_SERVICE_NAMES and (policy["service_mode"] == "select" or name in DOMESTIC_FINANCE_SERVICE_NAMES):
            valid = ["direct", *[item for item in valid if item != "direct"]]
        outbounds.append({"type": "selector", "tag": name, "outbounds": valid})
    for name, group in custom_node_groups.items():
        if group["mode"] == "url-test":
            outbounds.append({"type": "urltest", "tag": name, "outbounds": group["members"],
                             "url": "https://www.gstatic.com/generate_204", "interval": "5m", "tolerance": 50})
        else:
            outbounds.append({"type": "selector", "tag": name, "outbounds": group["members"]})
    for group in chain_groups:
        health = group["health_check"]
        outbounds.append({"type": "urltest", "tag": group["name"], "outbounds": group["members"],
                          "url": health["url"], "interval": f"{health['interval']}s",
                          "idle_timeout": f"{max(1800, health['interval'] * 2)}s",
                          "tolerance": health["tolerance"]})

    route_rules: list[dict] = [
        {"action": "sniff"},
        {"protocol": "dns", "action": "hijack-dns"},
        {"domain_suffix": ["localhost", "local"], "outbound": "direct"},
        {"ip_is_private": True, "outbound": "direct"},
        {"domain_suffix": [d for _, domains, _ in SERVICES for d in domains], "outbound": "节点选择"},
    ]
    # Replace the broad service rule with per-service rules so each group is
    # selectable in sing-box just as it is in the Clash.Meta profile.
    route_rules.pop()
    for name, domains, _ in _ordered_services(policy):
        route_rules.append({"domain_suffix": domains, "outbound": name})
    route_rules.extend([
        {"domain": CTRADER_DIRECT_DOMAINS, "outbound": "direct"},
        {"domain": CTRADER_PLUGIN_DOMAINS, "outbound": "cTrader插件算法"},
        {"domain": PEPPERSTONE_MT5_DOMAINS, "outbound": PEPPERSTONE_MT5_GROUP},
    ])
    static_rules = _static_rules(source)
    if static_rules:
        known_targets = {"direct", "block", "节点选择", FINAL_GROUP, "自动选择", *region_tags, *(name for name, _, _ in SERVICES)}
        compiled = []
        for rule in static_rules:
            target = {"DIRECT": "direct", "REJECT": "block"}.get(rule["outbound"], rule["outbound"])
            if target not in known_targets:
                raise ValueError(f"sing-box static rule outbound not found: {rule['outbound']}")
            compiled.append({rule["type"]: [rule["value"]], "outbound": target})
        route_rules[2:2] = compiled
    engine_rules = _engine_rules(source, "singbox")
    if engine_rules:
        known_targets = {"direct", "block", "节点选择", FINAL_GROUP, "自动选择", *region_tags, *(name for name, _, _ in SERVICES)}
        compiled = []
        for rule in engine_rules:
            target = {"DIRECT": "direct", "REJECT": "block"}.get(rule["outbound"], rule["outbound"])
            if target not in known_targets:
                raise ValueError(f"sing-box rule outbound not found: {rule['outbound']}")
            compiled.append({rule["type"]: [rule["value"]], "outbound": target})
        route_rules[2:2] = compiled
    providers = _rule_providers(source, "singbox")
    rule_sets = []
    if providers:
        provider_rules = []
        known_targets = {"direct", "block", "节点选择", FINAL_GROUP, "自动选择", *region_tags, *(name for name, _, _ in SERVICES)}
        for provider in providers:
            tag = provider["name"]
            rule_sets.append({
                "tag": tag,
                "type": "remote",
                "format": provider.get("singbox_format", "binary"),
                "url": provider["url"],
                "download_detour": "节点选择",
                "update_interval": f"{provider['interval']}s",
            })
            target = {"DIRECT": "direct", "REJECT": "block"}.get(provider["outbound"], provider["outbound"])
            if target not in known_targets:
                raise ValueError(f"sing-box rule provider outbound not found: {provider['outbound']}")
            provider_rules.append({"rule_set": [tag], "outbound": target})
        route_rules[4:4] = provider_rules
    inbounds = [
        {"type": "mixed", "tag": "mixed-in", "listen": "127.0.0.1", "listen_port": 7890}
    ]
    if tun:
        inbounds.append({
            "type": "tun",
            "tag": "tun-in",
            "interface_name": "sing-box",
            "address": ["172.19.0.1/30", "fdfe:dcba:9876::1/126"],
            "auto_route": True,
            "strict_route": True,
            "stack": "mixed",
        })
    result = {
        "log": {"level": "info"},
        "dns": {
            "servers": [
                {"type": "local", "tag": "local"},
                {
                    "type": "https",
                    "tag": "remote",
                    "server": "1.1.1.1",
                    "server_port": 443,
                    "path": "/dns-query",
                    "tls": {"enabled": True, "server_name": "cloudflare-dns.com"},
                    "detour": "节点选择",
                },
            ],
            "final": "remote",
            "strategy": "prefer_ipv4",
        },
        "inbounds": inbounds,
        "outbounds": outbounds,
        "route": {
            "auto_detect_interface": True,
            "default_domain_resolver": "local",
            "rules": route_rules,
            "final": FINAL_GROUP,
        },
    }
    if rule_sets:
        result["route"]["rule_set"] = rule_sets
    result = _apply_singbox_rule_policy(result, policy)
    _validate_singbox_tags(result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True, help="node subscription URL")
    parser.add_argument("--output", default="光之国-clashmeta-full.yaml")
    parser.add_argument("--target", choices=["ClashMeta", "Stash", "Egern", "Loon", "sing-box", "JSON", "V2Ray"], default="ClashMeta")
    parser.add_argument("--tun", action="store_true", help="add a TUN inbound to the sing-box output")
    args = parser.parse_args()
    try:
        source = download(args.url)
        if args.target == "Egern":
            if args.tun:
                raise ValueError("Egern output does not support --tun")
            config = build_egern(source)
        elif args.target == "Stash":
            if args.tun:
                raise ValueError("Stash output does not support --tun")
            config = build_stash(source)
        elif args.target == "Loon":
            if args.tun:
                raise ValueError("Loon output does not support --tun")
            config = build_loon(source)
        elif args.target == "sing-box":
            config = build_singbox(source, tun=args.tun)
        elif args.target == "JSON":
            config = build_plain_json(source)
        elif args.target == "V2Ray":
            if args.tun:
                raise ValueError("V2Ray JSON does not include a TUN inbound; use sing-box TUN output")
            config = build_v2ray(source)
        else:
            config = build(source)
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        if args.target == "Loon":
            output.write_text(config, encoding="utf-8")
        elif args.target in {"sing-box", "JSON", "V2Ray"}:
            output.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        else:
            output.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8")
    except Exception as exc:  # concise CLI error; never print the URL
        print(f"生成失败: {exc}", file=sys.stderr)
        return 1
    print(f"已生成: {output.resolve()}")
    if args.target == "sing-box":
        print(f"节点: {len([x for x in config['outbounds'] if x.get('type') in {'vless', 'vmess', 'trojan', 'tuic', 'shadowsocks', 'hysteria2'}])}，出站: {len(config['outbounds'])}，路由规则: {len(config['route']['rules'])}")
    elif args.target == "JSON":
        print(f"节点: {len(config['proxies'])}")
    elif args.target == "V2Ray":
        print(f"节点: {len(config['outbounds']) - 2}，出站: {len(config['outbounds'])}")
    elif args.target == "Egern":
        print(f"节点: {len(config['proxies'])}，策略组: {len(config['policy_groups'])}，规则: {len(config['rules'])}")
    elif args.target == "Loon":
        print("Loon 配置已写入")
    else:
        print(f"节点: {len(config['proxies'])}，策略组: {len(config['proxy-groups'])}，规则: {len(config['rules'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
