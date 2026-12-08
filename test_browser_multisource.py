import threading
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml
from app import Handler, LimitedHTTPServer
from short_links import ShortLinkStore

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, 'install requirements-dev.txt and Playwright Chromium')
class MultiSourceBrowserTests(unittest.TestCase):
    def test_new_short_link_can_be_backed_up_and_revoked(self):
        server = LimitedHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as directory:
                key = Path(directory) / 'key'; key.write_bytes(os.urandom(32))
                store = ShortLinkStore(directory, key)
                with patch('app.short_store', store), patch('app.fetch_subscription', return_value=b'proxies: [{name: One, type: socks5, server: 192.0.2.1, port: 1080}]'):
                    with sync_playwright() as playwright:
                        browser = playwright.chromium.launch(headless=True)
                        try:
                            page = browser.new_page(viewport={'width': 390, 'height': 844})
                            page.goto(f'http://127.0.0.1:{server.server_port}/')
                            page.locator('input[name="mode"][value="nodes"]').check()
                            page.locator('#subscription-url').fill('https://one.example/sub')
                            page.locator('#fetch-subscription-server').click()
                            page.locator('#subscription-status').get_by_text('订阅已读取', exact=False).wait_for()
                            page.locator('#load-nodes-from-input').click()
                            page.locator('#input-nodes-status').get_by_text('1', exact=False).wait_for()
                            page.locator('#auto-link-section summary').click()
                            page.locator('#link-consent').check()
                            page.locator('#create-short-link').click()
                            page.locator('#link-status').get_by_text('短链接已创建', exact=False).wait_for()
                            url = page.locator('#auto-link').input_value()
                            self.assertEqual(page.request.get(url).status, 200)
                            page.locator('#save-subscription').click()
                            page.locator('#subscription-name').fill('可撤销订阅')
                            page.locator('#subscription-form button[type=submit]').click()
                            page.get_by_role('button', name='编辑订阅').click()
                            page.locator('#subscription-name').fill('已重命名')
                            page.locator('#subscription-form button[type=submit]').click()
                            page.locator('#subscription-backup-open').click()
                            page.locator('#subscription-backup-password').fill('a-long-test-password')
                            path = Path(directory) / 'backup.json'
                            with page.expect_download() as download:
                                page.locator('#subscription-backup-export').click()
                            download.value.save_as(path)
                            page.locator('#subscription-backup-close').click()
                            page.once('dialog', lambda dialog: dialog.accept())
                            page.get_by_role('button', name='删除订阅').click()
                            page.locator('#subscription-backup-open').click()
                            page.locator('#subscription-backup-password').fill('a-long-test-password')
                            page.locator('#subscription-backup-import').set_input_files(str(path))
                            page.locator('#subscription-backup-status').get_by_text('已导入 1 条', exact=False).wait_for()
                            page.locator('#subscription-backup-close').click()
                            page.once('dialog', lambda dialog: dialog.accept())
                            page.get_by_role('button', name='撤销短链接').click()
                            page.locator('#subscription-center-status').get_by_text('短链接已撤销').wait_for()
                            self.assertEqual(page.request.get(url).status, 400)
                            self.assertIn('已撤销', page.locator('#subscription-list').inner_text())
                            self.assertFalse(page.evaluate('document.documentElement.scrollWidth > innerWidth'))
                        finally:
                            browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_node_files_do_not_overwrite_later_edits(self):
        server = LimitedHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    page = browser.new_page()
                    page.goto(f'http://127.0.0.1:{server.server_port}/')
                    page.locator('input[name="mode"][value="nodes"]').check()
                    page.evaluate("File.prototype.text = async function() { await new Promise(resolve => setTimeout(resolve, 500)); return 'old file'; }")
                    sample = {'name': 'nodes.yaml', 'mimeType': 'text/yaml', 'buffer': b'old file'}
                    page.locator('#file').set_input_files(sample)
                    page.locator('#content').fill('new primary content')
                    page.locator('#status').get_by_text('未覆盖当前输入', exact=False).wait_for()
                    self.assertEqual(page.locator('#content').input_value(), 'new primary content')
                    page.locator('#additional-sources-section summary').click()
                    page.locator('#add-source').click()
                    page.locator('#status').evaluate("node => { node.textContent = ''; }")
                    page.locator('.source-file').set_input_files(sample)
                    page.locator('.extra-source-content').fill('new additional content')
                    page.locator('#status').get_by_text('未覆盖当前输入', exact=False).wait_for()
                    self.assertEqual(page.locator('.extra-source-content').input_value(), 'new additional content')
                finally:
                    browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_two_source_link_creation_refresh_and_stale_input(self):
        server = LimitedHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        sources = {
            'https://one.example/sub': b'proxies: [{name: One, type: socks5, server: 192.0.2.1, port: 1080}]',
            'https://two.example/sub': b'proxies: [{name: Two, type: socks5, server: 192.0.2.2, port: 1080}]',
        }
        try:
            with patch('app.fetch_subscription', side_effect=lambda url, **kwargs: sources[url]):
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(headless=True)
                    try:
                        page = browser.new_page(viewport={'width': 390, 'height': 844})
                        page.goto(f'http://127.0.0.1:{server.server_port}/')
                        page.locator('input[name="mode"][value="nodes"]').check()
                        page.locator('#subscription-url').fill('https://one.example/sub')
                        page.locator('#fetch-subscription-server').click()
                        page.locator('#subscription-status').get_by_text('订阅已读取', exact=False).wait_for()
                        page.locator('#additional-sources-section summary').click()
                        page.locator('#add-source').click()
                        page.locator('.extra-source-url').fill('https://two.example/sub')
                        page.locator('.extra-source').get_by_role('button', name='服务器读取').click()
                        page.locator('#status').get_by_text('其他订阅已读取', exact=False).wait_for()
                        page.locator('#load-nodes-from-input').click()
                        page.locator('#input-nodes-status').get_by_text('2', exact=False).wait_for()
                        page.locator('#auto-link-section summary').click()
                        page.locator('#link-consent').check()
                        page.locator('#create-link').click()
                        page.locator('#link-status').get_by_text('链接已创建', exact=False).wait_for()
                        url = page.locator('#auto-link').input_value()
                        response = page.request.get(url)
                        self.assertEqual(response.status, 200)
                        self.assertEqual([node['name'] for node in yaml.safe_load(response.text())['proxies']], ['One', 'Two'])
                        page.locator('.extra-source-url').fill('https://changed.example/sub')
                        page.locator('#create-link').click()
                        self.assertIn('服务器读取每个其他订阅', page.locator('#link-status').inner_text())
                        self.assertFalse(page.evaluate('document.documentElement.scrollWidth > innerWidth'))
                    finally:
                        browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


if __name__ == '__main__':
    unittest.main()
