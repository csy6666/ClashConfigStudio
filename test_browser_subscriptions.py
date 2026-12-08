import json
import tempfile
import threading
from pathlib import Path
import unittest

from app import Handler, LimitedHTTPServer

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, "install requirements-dev.txt and Playwright Chromium")
class SubscriptionBrowserTests(unittest.TestCase):
    def test_backup_import_over_capacity_preserves_existing_records(self):
        server = LimitedHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    page = browser.new_page()
                    page.goto(f"http://127.0.0.1:{server.server_port}/")
                    key = 'clash-config-studio-subscriptions-v1'
                    entries = [{'id': str(i), 'name': f'Entry {i}', 'url': f'https://example.com/{i}', 'updated': '2026-01-01T00:00:00.000Z'} for i in range(200)]
                    page.evaluate('(data) => localStorage.setItem(data.key, JSON.stringify(data.entries))', {'key': key, 'entries': entries})
                    page.locator('#subscription-center-tab').click()
                    page.locator('#subscription-backup-open').click()
                    page.locator('#subscription-backup-password').fill('a-long-test-password')
                    with tempfile.TemporaryDirectory() as directory:
                        path = Path(directory) / 'backup.json'
                        with page.expect_download() as download:
                            page.locator('#subscription-backup-export').click()
                        download.value.save_as(path)
                        existing = [{'id': 'other', 'name': 'Other', 'url': 'https://example.org/', 'updated': '2026-01-01T00:00:00.000Z'}]
                        page.evaluate('(data) => localStorage.setItem(data.key, JSON.stringify(data.entries))', {'key': key, 'entries': existing})
                        page.locator('#subscription-backup-password').fill('a-long-test-password')
                        page.locator('#subscription-backup-import').set_input_files(str(path))
                        page.locator('#subscription-backup-status').get_by_text('超过 200 条', exact=False).wait_for()
                        self.assertEqual(page.evaluate('(key) => JSON.parse(localStorage.getItem(key))', key), existing)
                finally:
                    browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_response_check_success_failure_and_changed_url(self):
        server = LimitedHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    page = browser.new_page(viewport={"width": 320, "height": 700})
                    page.goto(f"http://127.0.0.1:{server.server_port}/")
                    page.route('**/check-ok', lambda route: route.fulfill(status=200, body='proxies: []'))
                    page.route('**/check-empty', lambda route: route.fulfill(status=200, body=''))
                    page.locator('#subscription-center-tab').click()
                    page.locator('#subscription-add').click()
                    page.locator('#subscription-name').fill('检测测试')
                    page.locator('#subscription-link').fill(f'http://127.0.0.1:{server.server_port}/check-ok')
                    page.locator('#subscription-form button[type=submit]').click()
                    page.get_by_role('button', name='检测订阅响应').click()
                    page.locator('.subscription-check-result').get_by_text('响应成功', exact=False).wait_for()
                    page.get_by_role('button', name='编辑订阅').click()
                    page.locator('#subscription-link').fill(f'http://127.0.0.1:{server.server_port}/check-empty')
                    page.locator('#subscription-form button[type=submit]').click()
                    self.assertEqual(page.locator('.subscription-check-result').count(), 0)
                    page.get_by_role('button', name='检测订阅响应').click()
                    page.locator('.subscription-check-result').get_by_text('检测失败', exact=False).wait_for()
                    self.assertFalse(page.evaluate('document.documentElement.scrollWidth > innerWidth'))
                finally:
                    browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_encrypted_backup_restore_and_duplicate_handling(self):
        server = LimitedHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    page = browser.new_page(viewport={"width": 390, "height": 844})
                    page.goto(f"http://127.0.0.1:{server.server_port}/")
                    page.locator('#subscription-center-tab').click()
                    page.locator('#subscription-add').click()
                    page.locator('#subscription-name').fill('备份测试')
                    page.locator('#subscription-link').fill('https://example.com/sub?token=secret-test')
                    page.locator('#subscription-form button[type=submit]').click()
                    page.locator('#subscription-backup-open').click()
                    page.locator('#subscription-backup-password').fill('a-long-test-password')
                    with tempfile.TemporaryDirectory() as directory:
                        path = Path(directory) / 'backup.json'
                        with page.expect_download() as download:
                            page.locator('#subscription-backup-export').click()
                        download.value.save_as(path)
                        data = path.read_text(encoding='utf-8')
                        self.assertNotIn('secret-test', data)
                        self.assertEqual(json.loads(data)['format'], 'clash-config-studio-encrypted-subscriptions')
                        page.locator('#subscription-backup-password').fill('incorrect-password')
                        page.locator('#subscription-backup-import').set_input_files(str(path))
                        page.locator('#subscription-backup-status').get_by_text('密码错误或备份已损坏。').wait_for()
                        self.assertEqual(page.locator('.subscription-row-item').count(), 1)
                        page.locator('#subscription-backup-password').fill('a-long-test-password')
                        page.locator('#subscription-backup-import').set_input_files(str(path))
                        page.locator('#subscription-backup-status').get_by_text('已导入 0 条，跳过 1 条已有链接。').wait_for()
                        page.locator('#subscription-backup-close').click()
                        page.once('dialog', lambda dialog: dialog.accept())
                        page.get_by_role('button', name='删除订阅').click()
                        page.locator('#subscription-backup-open').click()
                        page.locator('#subscription-backup-password').fill('a-long-test-password')
                        page.locator('#subscription-backup-import').set_input_files(str(path))
                        page.locator('#subscription-backup-status').get_by_text('已导入 1 条，跳过 0 条已有链接。').wait_for()
                        self.assertIn('备份测试', page.locator('#subscription-list').inner_text())
                        self.assertFalse(page.evaluate('document.documentElement.scrollWidth > innerWidth'))
                finally:
                    browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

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
