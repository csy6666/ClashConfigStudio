import unittest

import yaml
from app import diagnose_config, generate, parse_nodes, preview, RULE_PRESETS


class GenerateTests(unittest.TestCase):
    def test_diagnostics_are_target_specific_non_mutating_and_redacted(self):
        import copy, json
        config = {'proxies':[{'name':'private-node','type':'anytls','server':'secret.example','password':'secret-password'}], 'proxy-groups':[{'name':'group','type':'select','proxies':['private-node']}], 'rules':['MATCH,group']}
        original = copy.deepcopy(config)
        legacy = diagnose_config(config, 'clash-meta-legacy')
        self.assertIn('legacy-protocol', [item['code'] for item in legacy['diagnostics']])
        self.assertNotIn('legacy-protocol', [item['code'] for item in diagnose_config(config, 'mihomo')['diagnostics']])
        self.assertNotIn('secret', json.dumps(legacy))
        self.assertEqual(config, original)
        self.assertEqual(diagnose_config({'rules':['MATCH,DIRECT']})['diagnostics'][0]['level'], 'warning')
        self.assertIn('empty-policy-group', [item['code'] for item in diagnose_config({'proxy-groups':[{'name':'empty','type':'select','proxies':[]}]})['diagnostics']])
        with self.assertRaises(ValueError): diagnose_config(config, 'unsupported')
    def test_preset_rules_do_not_reference_removed_groups(self):
        for preset in RULE_PRESETS:
            with self.subTest(preset=preset):
                config = yaml.safe_load(generate({'mode':'template', 'preset':preset}))
                targets = {group['name'] for group in config['proxy-groups']} | {'DIRECT', 'REJECT', 'PASS'}
                for rule in config['rules']:
                    parts = rule.split(',')
                    target = parts[1] if parts[0] == 'MATCH' else parts[2]
                    self.assertIn(target, targets, rule)

    def test_stable_subscription_selections_reject_ambiguous_nodes(self):
        content = 'proxies: [{name: One, type: socks5, server: 192.0.2.1, port: 1080}, {name: Two, type: socks5, server: 192.0.2.1, port: 1080}]'
        node_id = parse_nodes(content)[0]['_node_id']
        for options in ({'excluded_node_ids':[node_id]}, {'node_renames_by_id':[{'node_id':node_id, 'name':'Renamed'}]}, {'custom_node_groups':[{'name':'Group', 'mode':'select', 'node_ids':[node_id]}]}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                generate({'mode':'nodes', 'preset':'full', 'content':content, 'options':options})

    def test_chain_selects_specific_endpoint_variant(self):
        content = 'proxies: [{name: Entry, type: socks5, server: 192.0.2.1, port: 1080}, {name: Exit, type: vmess, server: exit.example, port: 443, uuid: 00000000-0000-0000-0000-000000000001, alterId: 0, cipher: auto, tls: true, network: ws}]'
        nodes = parse_nodes(content)
        options = {"endpoint_overrides": [{"node_ids": [nodes[1]["_node_id"]], "addresses": ["192.0.2.2", "192.0.2.3"], "mode": "expand"}]}
        payload = {"mode": "nodes", "preset": "full", "content": content, "options": options}
        choices = generate(payload, node_choices=True)
        self.assertEqual(len(choices), 3)
        self.assertNotIn("server", choices[1])
        options["proxy_chains"] = [{"name": "Chain", "hops": [choices[0]["name"], choices[2]["name"]], "hop_refs": [{"node_id": choices[0]["id"]}, {"node_id": choices[2]["id"], "variant_id": choices[2]["variant_id"]}]}]
        config = yaml.safe_load(generate(payload))
        self.assertTrue(any(node.get("server") == "192.0.2.3" and node.get("dialer-proxy") for node in config["proxies"]))
        options["endpoint_overrides"][0]["addresses"][1] = "192.0.2.4"
        with self.assertRaises(ValueError):
            generate(payload)

    def test_template_contains_no_nodes_and_defaults_to_direct(self):
        config = yaml.safe_load(generate({"mode": "template", "preset": "standard"}))
        self.assertEqual(config["proxies"], [])
        self.assertEqual(config["proxy-groups"][0]["proxies"], ["DIRECT"])
        self.assertEqual(config["rules"][-1], "MATCH,节点选择")

    def test_imported_node_and_global_rules(self):
        content = "proxies:\n  - {name: Example, type: socks5, server: 192.0.2.1, port: 1080, username: user, password: secret}\n"
        config = yaml.safe_load(generate({"mode": "nodes", "preset": "global", "content": content}))
        self.assertEqual(config["proxies"][0]["password"], "secret")
        self.assertEqual(config["proxy-groups"][0]["proxies"], ["Example", "DIRECT"])
        self.assertEqual(config["rules"], ["MATCH,节点选择"])

    def test_preview_matches_output_without_node_credentials(self):
        import json
        content = 'proxies: [{name: Example, type: socks5, server: private.example, port: 1080, username: secret_user, password: secret_password}]'
        payload = {"mode":"nodes", "preset":"global", "content":content}
        result = preview(payload)
        self.assertEqual(result["node_count"], 1)
        self.assertEqual(result["protocols"], {"socks5":1})
        self.assertEqual(result["rules"], ["MATCH,节点选择"])
        self.assertEqual(result["groups"][0]["members"], ["Example", "DIRECT"])
        self.assertEqual(result["groups"][0]["count"], 2)
        encoded = json.dumps(result, ensure_ascii=False)
        self.assertNotIn("secret_user", encoded)
        self.assertNotIn("secret_password", encoded)
        self.assertNotIn("private.example", encoded)
        with self.assertRaises(ValueError):
            preview({"mode":"nodes", "preset":"global", "content":""})

    def test_missing_nodes_rejected(self):
        with self.assertRaises(ValueError):
            generate({"mode": "nodes", "preset": "standard", "content": ""})

    def test_multiple_sources_are_merged_in_order_and_bounded(self):
        sources = ["proxies: [{name: Shared, type: socks5, server: 192.0.2.1, port: 1080}]", "proxies: [{name: Shared, type: socks5, server: 192.0.2.2, port: 1080}]"]
        preview = parse_nodes(sources)
        self.assertEqual([node["name"] for node in preview], ["Shared", "Shared-2"])
        config = yaml.safe_load(generate({"mode":"nodes", "preset":"global", "sources":sources, "options":{"excluded_node_indices":[0]}}))
        self.assertEqual([node["server"] for node in config["proxies"]], ["192.0.2.2"])
        for invalid in ([], [sources[0], ""], [sources[0]] * 9, [sources[0], 1]):
            with self.subTest(sources=invalid), self.assertRaises(ValueError):
                parse_nodes(invalid)

    def test_node_sort_respects_renames_and_stable_group_membership(self):
        content = "proxies: [{name: Zebra, type: socks5, server: 192.0.2.1, port: 1080}, {name: Alpha, type: http, server: 192.0.2.2, port: 8080}]"
        nodes = parse_nodes(content)
        group = {"name":"My group", "mode":"select", "node_ids":[nodes[0]["_node_id"]]}
        options = {"node_sort":"name", "node_renames":[{"index":0,"name":"Aardvark"}], "custom_node_groups":[group]}
        config = yaml.safe_load(generate({"mode":"nodes", "preset":"full", "content":content, "options":options}))
        self.assertEqual([node["name"] for node in config["proxies"]], ["Aardvark", "Alpha"])
        self.assertEqual(next(item for item in config["proxy-groups"] if item["name"] == "My group")["proxies"], ["Aardvark"])
        options["node_sort"] = "protocol"
        config = yaml.safe_load(generate({"mode":"nodes", "preset":"full", "content":content, "options":options}))
        self.assertEqual([node["name"] for node in config["proxies"]], ["Alpha", "Aardvark"])
        options["node_sort"] = "invalid"
        with self.assertRaises(ValueError):
            generate({"mode":"nodes", "preset":"full", "content":content, "options":options})

    def test_source_cannot_supply_internal_node_identity(self):
        content = 'proxies: [{name: Forged, type: socks5, server: 192.0.2.1, port: 1080, _node_id: "000000000000000000000000"}]'
        with self.assertRaises(ValueError):
            parse_nodes(content)

    def test_all_presets_have_nonempty_groups(self):
        for preset in RULE_PRESETS:
            with self.subTest(preset=preset):
                config = yaml.safe_load(generate({"mode": "template", "preset": preset}))
                self.assertTrue(all(group.get("proxies") for group in config["proxy-groups"]))
                self.assertEqual(config["proxies"], [])

    def test_custom_options_and_rules(self):
        config = yaml.safe_load(generate({"mode": "template", "preset": "full", "options": {"port": 1234, "dns": "redir-host", "ipv6": False, "allow-lan": True, "custom_rules": "DOMAIN-SUFFIX,example.com,DIRECT"}}))
        self.assertEqual(config["mixed-port"], 1234)
        self.assertEqual(config["dns"]["enhanced-mode"], "redir-host")
        self.assertFalse(config["dns"]["ipv6"])
        self.assertTrue(config["allow-lan"])
        self.assertEqual(config["rules"][0], "DOMAIN-SUFFIX,example.com,DIRECT")

    def test_dns_presets_apply_to_simple_and_full_modes(self):
        for preset in ('standard', 'global', 'full'):
            with self.subTest(preset=preset):
                dns = yaml.safe_load(generate({'mode':'template','preset':preset,'options':{'dns_preset':'myclash'}}))['dns']
                self.assertTrue(dns['respect-rules'])
                self.assertIn('proxy-server-nameserver', dns)
                self.assertIn('geosite:cn', dns['nameserver-policy'])
                self.assertTrue(all('#节点选择' in entry for entry in dns['nameserver-policy']['geosite:geolocation-!cn']))
                dns = yaml.safe_load(generate({'mode':'template','preset':preset,'options':{'dns_preset':'proxy-all'}}))['dns']
                self.assertTrue(all('#节点选择' in entry for entry in dns['nameserver']))
        with self.assertRaises(ValueError):
            generate({'mode':'template','preset':'standard','options':{'dns_preset':'invalid'}})

    def test_custom_rules_validate_and_normalize_networks(self):
        options = {"custom_rules":"IP-CIDR,192.0.2.42/24,DIRECT,no-resolve\nIP-CIDR6,2001:db8::7/64,DIRECT,no-resolve"}
        config = yaml.safe_load(generate({"mode":"template", "preset":"standard", "options":options}))
        self.assertEqual(config["rules"][:2], ["IP-CIDR,192.0.2.0/24,DIRECT,no-resolve", "IP-CIDR6,2001:db8::/64,DIRECT,no-resolve"])
        for rule in ["IP-CIDR,invalid,DIRECT", "IP-CIDR,2001:db8::/32,DIRECT", "IP-CIDR6,192.0.2.0/24,DIRECT", "DOMAIN-SUFFIX,invalid value,DIRECT", "DOMAIN,example.com,DIRECT,no-resolve"]:
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                generate({"mode":"template", "preset":"standard", "options":{"custom_rules":rule}})

    def test_unknown_rule_target_rejected(self):
        with self.assertRaises(ValueError):
            generate({"mode": "template", "preset": "full", "options": {"custom_rules": "DOMAIN,example.com,missing"}})

    def test_visual_custom_selection_changes_output(self):
        options = {"services": ["Telegram"], "regions": ["日本"], "include_ads": False, "include_geo": False, "include_c_trader": False, "include_mt5": False, "icon_set": "qure-color", "dns_preset": "myclash", "custom_rules": "DOMAIN-SUFFIX,example.com,Telegram"}
        config = yaml.safe_load(generate({"mode": "template", "preset": "custom", "options": options}))
        names = {group["name"] for group in config["proxy-groups"]}
        self.assertIn("Telegram", names)
        self.assertIn("日本", names)
        self.assertNotIn("美国", names)
        self.assertNotIn("Netflix", names)
        self.assertEqual(config["rules"][0], "DOMAIN-SUFFIX,example.com,Telegram")
        self.assertFalse(any(rule.startswith("GEOSITE,category-ads-all") for rule in config["rules"]))

    def test_custom_node_group_uses_preview_ids(self):
        content = "proxies:\n  - {name: Tokyo, type: socks5, server: 192.0.2.1, port: 1080}\n"
        node_id = parse_nodes(content)[0]["_node_id"]
        config = yaml.safe_load(generate({"mode": "nodes", "preset": "full", "content": content, "options": {"custom_node_groups": [{"name": "我的节点", "mode": "select", "node_ids": [node_id]}]}}))
        group = next(item for item in config["proxy-groups"] if item["name"] == "我的节点")
        self.assertEqual(group["proxies"], ["Tokyo"])
        self.assertIn("我的节点", config["proxy-groups"][0]["proxies"])

    def test_unknown_node_id_rejected(self):
        content = "proxies:\n  - {name: Tokyo, type: socks5, server: 192.0.2.1, port: 1080}\n"
        with self.assertRaises(ValueError):
            generate({"mode": "nodes", "preset": "full", "content": content, "options": {"custom_node_groups": [{"name": "组", "mode": "select", "node_ids": ["0" * 24]}]}})

    def test_excluded_nodes_not_in_output_or_groups(self):
        content = "proxies:\n  - {name: Tokyo, type: socks5, server: 192.0.2.1, port: 1080}\n  - {name: London, type: socks5, server: 192.0.2.2, port: 1080}\n"
        nodes = parse_nodes(content)
        config = yaml.safe_load(generate({"mode": "nodes", "preset": "full", "content": content, "options": {"excluded_node_indices": [0], "custom_node_groups": [{"name": "My group", "mode": "select", "node_ids": [nodes[1]["_node_id"]]}]}}))
        self.assertEqual([node["name"] for node in config["proxies"]], ["London"])
        self.assertEqual(next(group for group in config["proxy-groups"] if group["name"] == "My group")["proxies"], ["London"])
        with self.assertRaises(ValueError):
            generate({"mode": "nodes", "preset": "full", "content": content, "options": {"excluded_node_indices": [0], "custom_node_groups": [{"name": "My group", "mode": "select", "node_ids": [nodes[0]["_node_id"]]}]}})
        for invalid in ([0, 1], [2], [-1], [0, 0], [True]):
            with self.subTest(excluded=invalid), self.assertRaises(ValueError):
                generate({"mode": "nodes", "preset": "full", "content": content, "options": {"excluded_node_indices": invalid}})

    def test_renamed_node_preserves_group_membership(self):
        content = "proxies:\n  - {name: Tokyo, type: socks5, server: 192.0.2.1, port: 1080}\n  - {name: London, type: socks5, server: 192.0.2.2, port: 1080}\n"
        node_id = parse_nodes(content)[0]["_node_id"]
        options = {"node_renames": [{"index": 0, "name": "Japan renamed"}], "custom_node_groups": [{"name": "My group", "mode": "select", "node_ids": [node_id]}]}
        config = yaml.safe_load(generate({"mode": "nodes", "preset": "full", "content": content, "options": options}))
        self.assertEqual(config["proxies"][0]["name"], "Japan renamed")
        self.assertEqual(next(group for group in config["proxy-groups"] if group["name"] == "My group")["proxies"], ["Japan renamed"])
        for renames in ([{"index": 0, "name": "London"}], [{"index": 0, "name": "DIRECT"}], [{"index": 0, "name": "bad,name"}], [{"index": 2, "name": "invalid"}], [{"index": 0, "name": "x"}, {"index": 0, "name": "y"}]):
            with self.subTest(renames=renames), self.assertRaises(ValueError):
                generate({"mode": "nodes", "preset": "full", "content": content, "options": {"node_renames": renames}})

    def test_endpoint_expansion_preserves_tls_websocket_and_group(self):
        content = "proxies:\n  - {name: Edge, type: vless, server: origin.example.com, port: 443, uuid: 00000000-0000-0000-0000-000000000000, tls: true, network: ws, ws-opts: {path: /ws}}\n"
        node_id = parse_nodes(content)[0]["_node_id"]
        options = {"node_renames": [{"index":0,"name":"Renamed"}], "endpoint_overrides": [{"node_ids":[node_id], "addresses":["192.0.2.1","192.0.2.2"], "mode":"expand", "name_suffix":"ISP"}], "custom_node_groups":[{"name":"My group","mode":"select","node_ids":[node_id]}]}
        config = yaml.safe_load(generate({"mode":"nodes", "preset":"full", "content":content, "options":options}))
        self.assertEqual([node["server"] for node in config["proxies"]], ["192.0.2.1", "192.0.2.2"])
        self.assertTrue(all(node["servername"] == "origin.example.com" and node["ws-opts"]["headers"]["Host"] == "origin.example.com" and node["ws-opts"]["path"] == "/ws" for node in config["proxies"]))
        self.assertEqual(next(group for group in config["proxy-groups"] if group["name"] == "My group")["proxies"], ["Renamed-ISP01", "Renamed-ISP02"])

    def test_endpoint_rejects_non_ws_and_unknown_nodes(self):
        content = "proxies:\n  - {name: Test, type: socks5, server: origin.example.com, port: 1080}\n"
        node_id = parse_nodes(content)[0]["_node_id"]
        for ids in ([node_id], ["0" * 24], []):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                generate({"mode":"nodes", "preset":"full", "content":content, "options":{"endpoint_overrides":[{"node_ids":ids, "addresses":["192.0.2.1"], "mode":"replace"}]}})

    def test_chain_uses_stable_references_after_rename(self):
        content = "proxies:\n  - {name: Entry, type: socks5, server: 192.0.2.1, port: 1080}\n  - {name: Exit, type: socks5, server: 192.0.2.2, port: 1080}\n"
        nodes = parse_nodes(content)
        chain = {"name": "Chain", "hops": ["Entry", "Exit"], "hop_refs": [{"node_id":node["_node_id"]} for node in nodes]}
        config = yaml.safe_load(generate({"mode":"nodes", "preset":"full", "content":content, "options":{"proxy_chains":[chain], "node_renames":[{"index":0,"name":"Renamed"}]}}))
        chain_node = next(node for node in config["proxies"] if node["name"] == "Chain")
        self.assertEqual(chain_node["dialer-proxy"], "Renamed")
        self.assertIn("Chain", next(group for group in config["proxy-groups"] if group["name"] == "节点选择")["proxies"])
        with self.assertRaises(ValueError):
            generate({"mode":"nodes", "preset":"full", "content":content, "options":{"proxy_chains":[chain], "excluded_node_indices":[0]}})
        with self.assertRaises(ValueError):
            generate({"mode":"nodes", "preset":"full", "content":content, "options":{"proxy_chains":[{"name":"Unsafe", "hops":["Entry", "Exit"]}]}})

    def test_chain_entry_group_whole_path_health(self):
        content = "proxies:\n  - {name: EntryA, type: socks5, server: 192.0.2.1, port: 1080}\n  - {name: EntryB, type: socks5, server: 192.0.2.2, port: 1080}\n  - {name: Exit, type: socks5, server: 192.0.2.3, port: 1080}\n"
        nodes = parse_nodes(content)
        group = {"name":"EntryGroup", "mode":"select", "node_ids":[node["_node_id"] for node in nodes[:2]]}
        chain = {"name":"WholeChain", "hops":["EntryGroup", "Exit"], "hop_refs":[{"group":"EntryGroup"}, {"node_id":nodes[2]["_node_id"]}], "health_check":{"mode":"url-test", "url":"https://example.com/test", "interval":300, "tolerance":50}}
        config = yaml.safe_load(generate({"mode":"nodes", "preset":"full", "content":content, "options":{"custom_node_groups":[group], "proxy_chains":[chain]}}))
        chain_group = next(item for item in config["proxy-groups"] if item["name"] == "WholeChain")
        self.assertEqual(chain_group["type"], "url-test")
        self.assertEqual(len(chain_group["proxies"]), 2)
        chain_nodes = [item for item in config["proxies"] if item["name"] in chain_group["proxies"]]
        self.assertEqual({item["dialer-proxy"] for item in chain_nodes}, {"EntryA", "EntryB"})
        with self.assertRaises(ValueError):
            generate({"mode":"nodes", "preset":"full", "content":content, "options":{"proxy_chains":[chain]}})

    def test_rules_can_target_custom_group_and_chain(self):
        content = "proxies:\n  - {name: Entry, type: socks5, server: 192.0.2.1, port: 1080}\n  - {name: Exit, type: socks5, server: 192.0.2.2, port: 1080}\n"
        nodes = parse_nodes(content)
        chain = {"name":"Chain", "hops":["Entry", "Exit"], "hop_refs":[{"node_id":node["_node_id"]} for node in nodes]}
        options = {"custom_node_groups":[{"name":"Custom", "mode":"select", "node_ids":[nodes[0]["_node_id"]]}], "proxy_chains":[chain], "custom_rules":"DOMAIN,one.example,Custom\nDOMAIN,two.example,Chain", "rule_providers":[{"name":"rules", "url":"https://example.com/rules.yaml", "behavior":"domain", "format":"yaml", "outbound":"Chain", "interval":3600}]}
        config = yaml.safe_load(generate({"mode":"nodes", "preset":"full", "content":content, "options":options}))
        self.assertEqual(config["rules"][:3], ["DOMAIN,one.example,Custom", "DOMAIN,two.example,Chain", "RULE-SET,rules,Chain"])
        self.assertTrue(any(node["name"] == "Chain" for node in config["proxies"]))
        with self.assertRaises(ValueError):
            generate({"mode":"nodes", "preset":"full", "content":content, "options":{"custom_rules":"DOMAIN,two.example,Chain"}})

    def test_service_mapping_includes_custom_group_and_rejects_stale_references(self):
        content = "proxies:\n  - {name: Tokyo, type: socks5, server: 192.0.2.1, port: 1080}\n"
        node_id = parse_nodes(content)[0]["_node_id"]
        group = {"name":"My group", "mode":"select", "node_ids":[node_id]}
        options = {"custom_node_groups":[group], "service_node_groups":{"Telegram":["My group"]}}
        config = yaml.safe_load(generate({"mode":"nodes", "preset":"full", "content":content, "options":options}))
        telegram = next(item for item in config["proxy-groups"] if item["name"] == "Telegram")
        self.assertIn("My group", telegram["proxies"])
        with self.assertRaises(ValueError):
            generate({"mode":"nodes", "preset":"full", "content":content, "options":{"custom_node_groups":[group], "service_node_groups":{"Telegram":["Missing"]}}})
        with self.assertRaises(ValueError):
            generate({"mode":"nodes", "preset":"custom", "content":content, "options":{"custom_node_groups":[group], "services":[], "service_node_groups":{"Telegram":["My group"]}}})

    def test_custom_service_order_changes_rule_priority(self):
        options = {"services":["Netflix", "Telegram"], "service_order":["Telegram", "Netflix"], "regions":[]}
        config = yaml.safe_load(generate({"mode":"template", "preset":"custom", "options":options}))
        rules = config["rules"]
        telegram = next(index for index, rule in enumerate(rules) if rule.endswith(",Telegram"))
        netflix = next(index for index, rule in enumerate(rules) if rule.endswith(",Netflix"))
        self.assertLess(telegram, netflix)
        options["service_order"] = ["Netflix", "Telegram"]
        config = yaml.safe_load(generate({"mode":"template", "preset":"custom", "options":options}))
        rules = config["rules"]
        self.assertLess(next(index for index, rule in enumerate(rules) if rule.endswith(",Netflix")), next(index for index, rule in enumerate(rules) if rule.endswith(",Telegram")))
        options["service_order"] = ["Netflix", "Missing"]
        with self.assertRaises(ValueError):
            generate({"mode":"template", "preset":"custom", "options":options})

    def test_special_rule_order_and_disabled_ctrader(self):
        options = {"services":["Telegram"], "service_order":["Telegram"], "regions":[], "include_ads":True, "include_geo":True, "include_c_trader":True, "include_mt5":True, "rule_order":["Telegram", "cTrader", "Pepperstone MT5", "广告拦截", "地理分流"]}
        config = yaml.safe_load(generate({"mode":"template", "preset":"custom", "options":options}))
        rules = config['rules']
        at = lambda substring: next(i for i, rule in enumerate(rules) if substring in rule)
        self.assertLess(at(',Telegram'), at(',cTrader插件算法'))
        self.assertLess(at(',Pepperstone-MT5'), at('category-ads-all'))
        self.assertLess(at('category-ads-all'), at('GEOSITE,cn,'))
        options['include_c_trader'] = False
        options['rule_order'].remove('cTrader')
        rules = yaml.safe_load(generate({"mode":"template", "preset":"custom", "options":options}))['rules']
        self.assertFalse(any('app.ctrader.com' in rule or 'cTrader插件算法' in rule for rule in rules))

    def test_custom_icon_override_validation(self):
        options = {'custom_icons':[{'group':'Telegram', 'url':'https://example.com/icon.png'}]}
        config = yaml.safe_load(generate({'mode':'template', 'preset':'full', 'options':options}))
        self.assertEqual(next(g for g in config['proxy-groups'] if g['name'] == 'Telegram')['icon'], 'https://example.com/icon.png')
        for icons in ([{'group':'Telegram','url':'http://example.com/a'}], [{'group':'Missing','url':'https://example.com/a'}], options['custom_icons'] * 2):
            with self.subTest(icons=icons), self.assertRaises(ValueError):
                generate({'mode':'template','preset':'full','options':{'custom_icons':icons}})

    def test_provider_output_and_priority(self):
        providers = [{"name":"custom_domains", "url":"https://example.com/rules.mrs", "behavior":"domain", "format":"mrs", "outbound":"DIRECT", "interval":3600}]
        config = yaml.safe_load(generate({"mode":"template", "preset":"standard", "options":{"rule_providers":providers, "custom_rules":"DOMAIN,local.example,REJECT"}}))
        self.assertEqual(config["rule-providers"]["custom_domains"]["path"], "./ruleset/custom_domains.mrs")
        self.assertEqual(config["rules"][:2], ["DOMAIN,local.example,REJECT", "RULE-SET,custom_domains,DIRECT"])

    def test_invalid_providers_rejected(self):
        valid = {"name":"test", "url":"https://example.com/rules.yaml", "behavior":"domain", "format":"yaml", "outbound":"DIRECT", "interval":3600}
        invalid = [dict(valid, url="http://example.com/rules"), dict(valid, url="https://user:secret@example.com/"), dict(valid, name="../oops"), dict(valid, outbound="missing"), dict(valid, interval=299), dict(valid, behavior="classical", format="mrs")]
        for provider in invalid:
            with self.subTest(provider=provider), self.assertRaises(ValueError):
                generate({"mode":"template", "preset":"standard", "options":{"rule_providers":[provider]}})
        with self.assertRaises(ValueError):
            generate({"mode":"template", "preset":"standard", "options":{"rule_providers":[valid, dict(valid, name="TEST")]}})


if __name__ == "__main__":
    unittest.main()
