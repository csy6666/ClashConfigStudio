import threading
import unittest

from app import Handler, LimitedHTTPServer

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, "install requirements-dev.txt and Playwright Chromium")
class SubscriptionBrowserTests(unittest.TestCase):
    def test_subscription_management_and_generated_link_handoff(self):
        server = LimitedHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    context = browser.new_context(viewport={"width": 390, "height": 844}, permissions=['clipboard-read', 'clipboard-write'])
                    page = context.new_page()
                    page.goto(f"http://127.0.0.1:{server.server_port}/")
                    page.locator('#subscription-center-tab').click()
                    page.locator('#subscription-add').click()
                    page.locator('#subscription-name').fill('测试订阅')
                    page.locator('#subscription-link').fill('https://example.com/sub?token=private')
                    page.locator('#subscription-form button[type=submit]').click()
                    self.assertEqual(page.locator('.subscription-row-item').count(), 1)
                    self.assertNotIn('private', page.locator('#subscription-list').inner_text())
                    page.reload()
                    page.locator('#subscription-center-tab').click()
                    page.locator('#subscription-search').fill('example.com')
                    self.assertEqual(page.locator('.subscription-row-item').count(), 1)
                    page.get_by_role('button', name='复制订阅链接').click()
                    self.assertEqual(page.evaluate('navigator.clipboard.readText()'), 'https://example.com/sub?token=private')
                    page.get_by_role('button', name='编辑订阅').click()
                    page.locator('#subscription-name').fill('已修改')
                    page.locator('#subscription-form button[type=submit]').click()
                    self.assertIn('已修改', page.locator('#subscription-list').inner_text())
                    page.locator('#subscription-add').click()
                    page.locator('#subscription-name').fill('重复')
                    page.locator('#subscription-link').fill('https://example.com/sub?token=private')
                    page.locator('#subscription-form button[type=submit]').click()
                    self.assertIn('已保存在', page.locator('#subscription-form-status').inner_text())
                    page.locator('#subscription-cancel').click()
                    page.once('dialog', lambda dialog: dialog.accept())
                    page.get_by_role('button', name='删除订阅').click()
                    self.assertEqual(page.locator('.subscription-row-item').count(), 0)
                    page.locator('#editor-center-tab').click()
                    page.locator('#auto-link').evaluate("e => { e.value = 'https://example.net/sub/generated'; }")
                    page.locator('#save-subscription').evaluate('e => { e.disabled = false; e.click(); }')
                    self.assertEqual(page.locator('#subscription-link').input_value(), 'https://example.net/sub/generated')
                    page.locator('#subscription-name').fill('生成的订阅')
                    page.locator('#subscription-form button[type=submit]').click()
                    page.locator('#subscription-search').fill('')
                    self.assertIn('生成的订阅', page.locator('#subscription-list').inner_text())
                    self.assertFalse(page.evaluate('document.documentElement.scrollWidth > innerWidth'))
                    context.close()
                finally:
                    browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


if __name__ == '__main__':
    unittest.main()
