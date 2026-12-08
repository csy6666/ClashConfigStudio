import json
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
