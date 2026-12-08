import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest

import yaml

from app import Handler, LimitedHTTPServer

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, "install requirements-dev.txt and Playwright Chromium")
class ImportRulesBrowserTests(unittest.TestCase):
    def test_compatibility_diagnostics_warn_and_block_empty_group(self):
        server=LimitedHTTPServer(('127.0.0.1',0), Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
        try:
            with sync_playwright() as playwright:
                browser=playwright.chromium.launch(headless=True)
                try:
                    page=browser.new_page(viewport={'width':390,'height':844}); page.goto(f'http://127.0.0.1:{server.server_port}/')
                    page.locator('input[name="mode"][value="import"]').check()
                    config={'proxies':[{'name':'Node','type':'anytls','server':'example.com','port':443,'password':'example-password'}], 'proxy-groups':[{'name':'A','type':'select','proxies':['Node']}], 'rules':['MATCH,A']}
                    page.locator('#import-content').fill(json.dumps(config)); page.locator('#import-parse').click()
                    page.locator('#import-diagnostic-target').select_option('clash-meta-legacy')
                    with page.expect_download(): page.locator('#import-export').click()
                    self.assertIn('旧版 Clash',page.locator('#import-diagnostics').inner_text())
                    config['proxy-groups'][0]['proxies']=[]
                    page.locator('#import-content').fill(json.dumps(config)); page.locator('#import-parse').click()
                    page.locator('#import-export').click()
                    page.locator('#import-status').get_by_text('阻止项',exact=False).wait_for()
                    self.assertIn('没有静态成员',page.locator('#import-diagnostics').inner_text())
                    self.assertFalse(page.evaluate('document.documentElement.scrollWidth > innerWidth'))
                finally: browser.close()
        finally: server.shutdown(); server.server_close(); thread.join(timeout=3)

    def test_renaming_nodes_and_groups_rewrites_references_and_edits_advanced_fields(self):
        server = LimitedHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        config = {
            'proxies': [
                {'name':'Entry', 'type':'vless', 'server':'entry.example', 'port':443, 'uuid':'00000000-0000-0000-0000-000000000000', 'tls':True, 'servername':'old.example', 'custom-field':{'preserve':True}},
                {'name':'Exit', 'type':'socks5', 'server':'exit.example', 'port':1080, 'dialer-proxy':'Entry'},
            ],
            'proxy-groups': [
                {'name':'Main', 'type':'select', 'proxies':['Entry','Backup'], 'url':'https://example.com/check', 'interval':300, 'tolerance':50, 'custom-option':'preserve'},
                {'name':'Backup', 'type':'select', 'proxies':['Exit','DIRECT']},
            ],
            'rules':['DOMAIN-SUFFIX,example.org,Main', 'MATCH,Entry'],
            'custom-root': {'keep':[1,2,3]},
        }
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    page = browser.new_page(viewport={'width':390,'height':844})
                    page.goto(f'http://127.0.0.1:{server.server_port}/')
                    page.locator('input[name="mode"][value="import"]').check()
                    page.locator('#import-content').fill(json.dumps(config))
                    page.locator('#import-parse').click()
                    page.locator('[data-import-tab="nodes"]').click()
                    entry = page.locator('#import-panel-nodes > details.import-group').nth(0)
                    entry.locator(':scope > summary').click()
                    entry.get_by_label('节点名称').fill('Main')
                    entry.get_by_label('节点名称').dispatch_event('change')
                    self.assertEqual(entry.get_by_label('节点名称').input_value(), 'Entry')
                    entry.get_by_label('节点名称').fill('DIRECT')
                    entry.get_by_label('节点名称').dispatch_event('change')
                    self.assertEqual(entry.get_by_label('节点名称').input_value(), 'Entry')
                    entry.get_by_label('节点名称').fill('Entry-New')
                    entry.get_by_label('节点名称').dispatch_event('change')
                    entry = page.locator('#import-panel-nodes > details.import-group').nth(0)
                    entry.locator('details.import-advanced > summary').click()
                    entry.get_by_label('UUID', exact=True).fill('00000000-0000-0000-0000-000000000001')
                    entry.get_by_label('UUID', exact=True).dispatch_event('change')
                    entry.get_by_label('TLS 服务器名称').fill('tls.example')
                    entry.get_by_label('TLS 服务器名称').dispatch_event('change')
                    page.locator('[data-import-tab="groups"]').click()
                    main_group = page.locator('#import-panel-groups > details.import-group').nth(0)
                    main_group.locator(':scope > summary').click()
                    main_group.get_by_label('策略组名称').fill('Primary')
                    main_group.get_by_label('策略组名称').dispatch_event('change')
                    main_group = page.locator('#import-panel-groups > details.import-group').nth(0)
                    main_group.locator(':scope > summary').click()
                    main_group.locator('details.import-advanced > summary').click()
                    main_group.get_by_label('测速间隔（秒）').fill('900')
                    main_group.get_by_label('测速间隔（秒）').dispatch_event('change')
                    with page.expect_download() as download:
                        page.locator('#import-export').click()
                    result = yaml.safe_load(download.value.path().read_text(encoding='utf-8'))
                    self.assertEqual(result['proxies'][0]['name'], 'Entry-New')
                    self.assertEqual(result['proxies'][0]['uuid'], '00000000-0000-0000-0000-000000000001')
                    self.assertEqual(result['proxies'][0]['servername'], 'tls.example')
                    self.assertEqual(result['proxies'][0]['custom-field'], {'preserve':True})
                    self.assertEqual(result['proxies'][1]['dialer-proxy'], 'Entry-New')
                    self.assertEqual(result['proxy-groups'][0]['name'], 'Primary')
                    self.assertEqual(result['proxy-groups'][0]['proxies'], ['Entry-New','Backup'])
                    self.assertEqual(result['proxy-groups'][0]['interval'], 900)
                    self.assertEqual(result['proxy-groups'][0]['custom-option'], 'preserve')
                    self.assertEqual(result['rules'], ['DOMAIN-SUFFIX,example.org,Primary','MATCH,Entry-New'])
                    self.assertEqual(result['custom-root'], {'keep':[1,2,3]})
                    binary = os.environ.get('CLASHSTUDIO_MIHOMO')
                    if binary:
                        with tempfile.TemporaryDirectory() as directory:
                            root = Path(directory)
                            exported = root / 'renamed.yaml'
                            exported.write_text(yaml.safe_dump(result, allow_unicode=True), encoding='utf-8')
                            checked = subprocess.run([binary, '-t', '-d', str(root), '-f', str(exported)], capture_output=True, timeout=30)
                            self.assertEqual(checked.returncode, 0, (checked.stdout + checked.stderr).decode('utf-8', errors='replace'))
                    self.assertFalse(page.evaluate('document.documentElement.scrollWidth > innerWidth'))
                finally:
                    browser.close()
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=3)

    def test_imported_cycles_and_dangling_references_block_preview_and_export(self):
        server = LimitedHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    page = browser.new_page()
                    page.goto(f'http://127.0.0.1:{server.server_port}/')
                    page.locator('input[name="mode"][value="import"]').check()
                    cyclic = {'proxy-groups':[{'name':'A','type':'select','proxies':['B']},{'name':'B','type':'select','proxies':['A']}], 'rules':['MATCH,A']}
                    page.locator('#import-content').fill(json.dumps(cyclic))
                    page.locator('#import-parse').click()
                    preview_calls = []
                    page.route('**/api/import-preview', lambda route: (preview_calls.append(1), route.fulfill(status=200, content_type='application/json', body='{}')))
                    page.locator('#import-preview').click()
                    self.assertIn('循环', page.locator('#import-status').inner_text())
                    self.assertEqual(preview_calls, [])
                    page.locator('#import-export').click()
                    self.assertIn('循环', page.locator('#import-status').inner_text())
                    dangling = {'proxy-groups':[{'name':'A','type':'select','proxies':['Missing']}], 'rules':['MATCH,A']}
                    page.locator('#import-content').fill(json.dumps(dangling))
                    page.locator('#import-parse').click()
                    page.locator('#import-export').click()
                    self.assertIn('不存在', page.locator('#import-status').inner_text())
                    dynamic = {'proxy-providers':{'feed':{'type':'file','path':'./feed.yaml'}}, 'proxy-groups':[{'name':'A','type':'select','use':['feed'],'proxies':['ProviderNode']}], 'rules':['MATCH,A']}
                    page.locator('#import-content').fill(json.dumps(dynamic))
                    page.locator('#import-parse').click()
                    with page.expect_download() as downloaded:
                        page.locator('#import-export').click()
                    self.assertEqual(yaml.safe_load(downloaded.value.path().read_text(encoding='utf-8'))['proxy-groups'][0]['proxies'], ['ProviderNode'])
                finally:
                    browser.close()
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=3)

    def test_edit_existing_providers_preserves_other_fields(self):
        server = LimitedHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        config = {
            'proxy-providers': {'nodes': {'type':'http', 'url':'https://example.com/nodes', 'path':'./nodes.yaml', 'interval':86400, 'health-check':{'enable':True, 'url':'https://example.com/check', 'interval':300, 'lazy':True, 'custom':'preserve'}, 'custom-header':{'Authorization':['private']}}},
            'rule-providers': {'rules': {'type':'http', 'behavior':'domain', 'url':'https://example.com/rules', 'path':'./rules.yaml', 'interval':86400, 'format':'yaml', 'custom':'preserve'}},
            'proxy-groups': [{'name':'Group', 'type':'select', 'use':['nodes']}], 'rules':['RULE-SET,rules,Group', 'MATCH,DIRECT'],
        }
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    page = browser.new_page(viewport={'width':390,'height':844})
                    page.goto(f'http://127.0.0.1:{server.server_port}/')
                    page.locator('input[name="mode"][value="import"]').check()
                    page.locator('#import-content').fill(json.dumps(config))
                    page.locator('#import-parse').click()
                    page.locator('[data-import-tab="nodes"]').click()
                    provider = page.locator('.import-provider').filter(has=page.locator('summary', has_text='nodes'))
                    provider.locator('summary').click()
                    provider.get_by_label('资源地址', exact=True).fill('https://example.net/new')
                    provider.get_by_label('资源地址', exact=True).dispatch_event('change')
                    provider.get_by_label('更新间隔（秒）', exact=True).fill('120000')
                    provider.get_by_label('更新间隔（秒）', exact=True).dispatch_event('change')
                    provider.get_by_label('健康检查间隔（秒）', exact=True).fill('0')
                    provider.get_by_label('健康检查间隔（秒）', exact=True).dispatch_event('change')
                    provider.get_by_label('启用健康检查', exact=True).uncheck()
                    rule = page.locator('.import-provider').filter(has=page.locator('summary', has_text='rules'))
                    rule.locator('summary').click()
                    rule.get_by_label('资源地址', exact=True).fill('not a url')
                    rule.get_by_label('资源地址', exact=True).dispatch_event('change')
                    self.assertEqual(rule.get_by_label('资源地址', exact=True).input_value(), 'https://example.com/rules')
                    rule.get_by_label('更新间隔（秒）', exact=True).fill('604800')
                    rule.get_by_label('更新间隔（秒）', exact=True).dispatch_event('change')
                    with page.expect_download() as download:
                        page.locator('#import-export').click()
                    result = yaml.safe_load(download.value.path().read_text(encoding='utf-8'))
                    config['proxy-providers']['nodes'].update({'url':'https://example.net/new', 'interval':120000})
                    config['proxy-providers']['nodes']['health-check'].update({'enable':False, 'interval':0})
                    config['rule-providers']['rules']['interval'] = 604800
                    self.assertEqual(result, config)
                    binary = os.environ.get('CLASHSTUDIO_MIHOMO')
                    if binary:
                        with tempfile.TemporaryDirectory() as directory:
                            root = Path(directory)
                            (root / 'nodes.yaml').write_text('proxies: [{name: Local, type: socks5, server: 127.0.0.1, port: 1080}]', encoding='utf-8')
                            (root / 'rules.yaml').write_text('payload: [example.org]', encoding='utf-8')
                            exported = root / 'edited.yaml'; exported.write_text(yaml.safe_dump(result), encoding='utf-8')
                            checked = subprocess.run([binary, '-t', '-d', str(root), '-f', str(exported)], capture_output=True, timeout=30)
                            self.assertEqual(checked.returncode, 0, (checked.stdout + checked.stderr).decode('utf-8', errors='replace'))
                    self.assertFalse(page.evaluate('document.documentElement.scrollWidth > innerWidth'))
                finally:
                    browser.close()
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=3)

    def test_import_keyboard_shortcuts_use_imported_configuration(self):
        server = LimitedHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    page = browser.new_page()
                    page.goto(f"http://127.0.0.1:{server.server_port}/")
                    page.locator('input[name="mode"][value="import"]').check()
                    page.locator('#import-content').fill('proxy-groups: [{name: Imported, type: select, proxies: [DIRECT]}]\nrules: [MATCH,Imported]')
                    page.locator('#import-parse').click()
                    page.locator('#import-workspace').wait_for()
                    page.keyboard.press('Control+Enter')
                    page.locator('.client-group-text').get_by_text('Imported').wait_for()
                    page.locator('#editor-center-tab').click()
                    with page.expect_download() as download_info:
                        page.keyboard.press('Control+Shift+Enter')
                    self.assertEqual(download_info.value.suggested_filename, 'mihomo-edited.yaml')
                    page.locator('#subscription-center-tab').click()
                    page.keyboard.press('Control+Enter')
                    self.assertTrue(page.locator('#subscription-center').is_visible())
                finally:
                    browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_file_read_does_not_overwrite_new_input(self):
        server = LimitedHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    page = browser.new_page()
                    page.goto(f"http://127.0.0.1:{server.server_port}/")
                    page.locator('input[name="mode"][value="import"]').check()
                    page.evaluate("File.prototype.text = async function() { await new Promise(resolve => setTimeout(resolve, 400)); return 'rules: [MATCH,DIRECT]'; }")
                    page.locator('#import-file').set_input_files({'name': 'config.yaml', 'mimeType': 'text/yaml', 'buffer': b'rules: [MATCH,DIRECT]'})
                    page.locator('#import-content').fill('mixed-port: 7890')
                    page.locator('#import-status').get_by_text('输入已变化，未覆盖当前内容。').wait_for()
                    self.assertEqual(page.locator('#import-content').input_value(), 'mixed-port: 7890')
                finally:
                    browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_group_add_rejects_indirect_cycle_and_allows_valid_member(self):
        server = LimitedHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        config = {"proxy-groups": [{"name": "A", "type": "select", "proxies": ["B"]}, {"name": "B", "type": "select", "proxies": ["C"]}, {"name": "C", "type": "select", "proxies": ["DIRECT"]}], "rules": ["MATCH,A"]}
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    page = browser.new_page()
                    page.goto(f"http://127.0.0.1:{server.server_port}/")
                    page.locator('input[name="mode"][value="import"]').check()
                    page.locator('#import-content').fill(json.dumps(config))
                    page.locator('#import-parse').click()
                    page.locator('[data-import-tab="groups"]').click()
                    group = page.locator('#import-panel-groups details').nth(2)
                    group.locator('summary').click()
                    group.locator('.import-add-row select').select_option('A')
                    group.get_by_role('button', name='添加成员').click()
                    self.assertIn('循环', page.locator('#import-status').inner_text())
                    self.assertEqual(group.locator('.import-row').count(), 1)
                    group.locator('.import-add-row select').select_option('REJECT')
                    group.get_by_role('button', name='添加成员').click()
                    with page.expect_download() as download_info:
                        page.locator('#import-export').click()
                    result = yaml.safe_load(download_info.value.path().read_text(encoding='utf-8'))
                    self.assertEqual(result['proxy-groups'][2]['proxies'], ['DIRECT', 'REJECT'])
                finally:
                    browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_complex_rules_survive_edit_reorder_and_export(self):
        server = LimitedHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        complex_rule = "AND,((DOMAIN-SUFFIX,example.com),(NETWORK,TCP)),DIRECT"
        unknown_rule = "FUTURE,a,b,c"
        config = {"mixed-port": 7890, "rules": [complex_rule, unknown_rule, "IP-CIDR,192.0.2.0/24,DIRECT,no-resolve", "DOMAIN,example.org,DIRECT", "MATCH,DIRECT"]}
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    page = browser.new_page(viewport={"width": 390, "height": 844})
                    page.goto(f"http://127.0.0.1:{server.server_port}/")
                    page.locator('input[name="mode"][value="import"]').check()
                    page.locator('#import-content').fill(json.dumps(config))
                    page.locator('#import-parse').click()
                    page.locator('[data-import-tab="rules"]').click()
                    rows = page.locator('#import-panel-rules .import-rule-row')
                    self.assertIn(complex_rule, rows.nth(0).inner_text())
                    self.assertIn(unknown_rule, rows.nth(1).inner_text())
                    self.assertEqual(rows.nth(0).locator('select').count(), 0)
                    self.assertEqual(rows.nth(1).locator('select').count(), 0)
                    self.assertEqual(rows.nth(2).locator('select[aria-label="规则类型"] option').count(), 3)
                    rows.nth(3).locator('input[aria-label="规则匹配内容"]').fill('edited.example')
                    rows.nth(3).locator('input[aria-label="规则匹配内容"]').dispatch_event('change')
                    rows.nth(1).get_by_role('button', name='上移规则').click()
                    with page.expect_download() as download_info:
                        page.locator('#import-export').click()
                    result = yaml.safe_load(download_info.value.path().read_text(encoding='utf-8'))
                    self.assertEqual(result['rules'], [unknown_rule, complex_rule, config['rules'][2], 'DOMAIN,edited.example,DIRECT', 'MATCH,DIRECT'])
                    self.assertFalse(page.evaluate('document.documentElement.scrollWidth > innerWidth'))
                finally:
                    browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


if __name__ == '__main__':
    unittest.main()
