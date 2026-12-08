import http.client
import json
import socket
import threading
import time
import unittest
from unittest.mock import patch

from app import Handler, LimitedHTTPServer


class HTTPTests(unittest.TestCase):
    def test_import_round_trip_preserves_extended_fields(self):
        import yaml
        content = '''mixed-port: 7890
dns:
  enable: true
  nameserver-policy: {"geosite:cn": ["https://dns.example/dns-query"]}
proxies:
  - {name: Node, type: socks5, server: 192.0.2.1, port: 1080, password: secret}
proxy-providers:
  remote: {type: http, url: "https://example.com/list", path: ./remote.yaml}
proxy-groups:
  - {name: Group, type: select, proxies: [Node, DIRECT], use: [remote], custom-extension: true}
rules: ["DOMAIN-SUFFIX,example.com,Group", "MATCH,DIRECT"]
custom-extension: {nested: [1, true, value]}
'''
        headers = {'Content-Type':'application/json'}
        connection = http.client.HTTPConnection(*self.address, timeout=3)
        try:
            connection.request('POST','/api/import-parse',json.dumps({'content':content}),headers)
            response = connection.getresponse(); self.assertEqual(response.status,200)
            parsed = json.loads(response.read())['config']
            parsed['mixed-port'] = 7891
            parsed['proxy-groups'][0]['proxies'] = ['DIRECT', 'Node']
            connection.request('POST','/api/import-preview',json.dumps({'config':parsed}),headers)
            response = connection.getresponse(); self.assertEqual(response.status,200)
            raw = response.read()
            summary = json.loads(raw)
            self.assertEqual(summary['groups'][0]['members'], ['DIRECT', 'Node'])
            self.assertTrue(summary['groups'][0]['dynamic'])
            self.assertNotIn(b'192.0.2.1', raw)
            self.assertNotIn(b'secret', raw)
            self.assertNotIn(b'example.com/list', raw)
            connection.request('POST','/api/import-export',json.dumps({'config':parsed}),headers)
            response = connection.getresponse(); self.assertEqual(response.status,200)
            result = yaml.safe_load(response.read())
            expected = yaml.safe_load(content); expected['mixed-port'] = 7891; expected['proxy-groups'][0]['proxies'] = ['DIRECT', 'Node']
            self.assertEqual(result, expected)
        finally:
            connection.close()

    def test_import_rejects_non_config_and_non_json_yaml(self):
        for content in ('hello', 'dns: [invalid]', 'proxies: [{name: x, extra: 2024-01-01}]', 'proxies: [{name: x, extra: {1: value}}]', 'dns: {enable: true, enable: false}', 'dns: {enable: on}', 'dns: {number: 9007199254740992}'):
            connection = http.client.HTTPConnection(*self.address, timeout=3)
            try:
                connection.request('POST','/api/import-parse',json.dumps({'content':content}),{'Content-Type':'application/json'})
                response = connection.getresponse(); self.assertEqual(response.status,400); response.read()
            finally:
                connection.close()

    def test_import_allows_yaml_merge_overrides(self):
        import app
        config = app.import_config({'content':'defaults: &common {type: select, proxies: [DIRECT]}\nproxy-groups:\n  - {<<: *common, name: Group, type: fallback}\nrules: [MATCH,DIRECT]'})
        self.assertEqual(config['proxy-groups'][0]['type'], 'fallback')

    def setUp(self):
        self.server = LimitedHTTPServer(("127.0.0.1", 0), Handler, max_concurrent=1, request_timeout=1)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.address = self.server.server_address

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def request(self, body, headers):
        connection = http.client.HTTPConnection(*self.address, timeout=3)
        try:
            connection.request("POST", "/api/generate", body=body, headers=headers)
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def test_json_request_and_content_type(self):
        status, body = self.request(json.dumps({"mode":"template", "preset":"global"}), {"Content-Type":"application/json"})
        self.assertEqual(status, 200)
        self.assertIn(b"proxy-groups", body)
        status, _ = self.request("{}", {"Content-Type":"text/plain"})
        self.assertEqual(status, 415)
        status, _ = self.request("[]", {"Content-Type":"application/json"})
        self.assertEqual(status, 400)

    def test_overload_and_idle_timeout_release_slot(self):
        slow = socket.create_connection(self.address, timeout=2)
        try:
            slow.sendall(b"POST /api/generate HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\nContent-Length: 100\r\n\r\n{")
            deadline = time.monotonic() + 2
            while self.server.slots._value and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertEqual(self.server.slots._value, 0)
            with socket.create_connection(self.address, timeout=2) as extra:
                extra.settimeout(2)
                try:
                    extra.sendall(b"GET /healthz HTTP/1.1\r\nHost: localhost\r\n\r\n")
                    response = extra.recv(1024)
                    self.assertTrue(not response or b" 503 " in response.split(b"\r\n", 1)[0])
                except (ConnectionResetError, ConnectionAbortedError):
                    pass
            deadline = time.monotonic() + 3
            while not self.server.slots._value and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertEqual(self.server.slots._value, 1)
            status, _ = self.request(json.dumps({"mode":"template", "preset":"global"}), {"Content-Type":"application/json"})
            self.assertEqual(status, 200)
        finally:
            slow.close()

    def test_ambiguous_length_rejected(self):
        with socket.create_connection(self.address, timeout=2) as connection:
            connection.sendall(b"POST /api/generate HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\nContent-Length: 2\r\nContent-Length: 2\r\n\r\n{}")
            self.assertIn(b" 400 ", connection.recv(1024).split(b"\r\n", 1)[0])

    def test_invalid_custom_rule_returns_redacted_error(self):
        payload = {"mode":"template", "preset":"standard", "options":{"custom_rules":"IP-CIDR,sensitive_invalid_value,DIRECT"}}
        status, body = self.request(json.dumps(payload), {"Content-Type":"application/json"})
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(body), {"error":"invalid_custom_rule"})
        self.assertNotIn(b"sensitive_invalid_value", body)

    def test_backup_script_is_served_without_cache(self):
        connection = http.client.HTTPConnection(*self.address, timeout=3)
        try:
            connection.request("GET", "/backup.js")
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            self.assertIn(b"AES-GCM", response.read())
        finally:
            connection.close()

    def test_temporary_subscription_fetch_is_redacted(self):
        from app import FetchError
        connection = http.client.HTTPConnection(*self.address, timeout=3)
        try:
            with patch("app.fetch_subscription", side_effect=FetchError("sensitive token")):
                connection.request("POST", "/api/fetch-subscription", body=json.dumps({"url":"https://example.com/?token=secret"}), headers={"Content-Type":"application/json"})
                response = connection.getresponse()
                self.assertEqual(response.status, 400)
                self.assertEqual(json.loads(response.read()), {"error":"subscription_fetch_failed"})
        finally:
            connection.close()

    def test_stateless_subscription_refreshes_without_saving_source(self):
        import base64
        import yaml
        raw = json.dumps({'version':1, 'url':'https://example.com/sub?token=secret', 'preset':'global', 'options':{'port':7890}}).encode()
        token = base64.urlsafe_b64encode(raw).decode().rstrip('=')
        first = b'proxies: [{name: First, type: socks5, server: 192.0.2.1, port: 1080}]'
        second = b'proxies: [{name: Second, type: socks5, server: 192.0.2.2, port: 1080}]'
        with patch('app.fetch_subscription', side_effect=[first, second]) as fetch:
            for expected in ('First', 'Second'):
                connection = http.client.HTTPConnection(*self.address, timeout=3)
                try:
                    connection.request('GET', '/sub/' + token)
                    response = connection.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.getheader('Cache-Control'), 'no-store')
                    self.assertEqual(yaml.safe_load(response.read())['proxies'][0]['name'], expected)
                finally:
                    connection.close()
        self.assertEqual(fetch.call_count, 2)

    def test_v3_refresh_merges_sources_and_fails_atomically(self):
        import base64
        import yaml
        from source_fetch import FetchError
        payload = {'version':3, 'urls':['https://one.example/sub', 'https://two.example/sub'], 'preset':'global', 'options':{}}
        token = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip('=')
        first = b'proxies: [{name: First, type: socks5, server: 192.0.2.1, port: 1080}]'
        second = b'proxies: [{name: Second, type: socks5, server: 192.0.2.2, port: 1080}]'
        with patch('app.fetch_subscription', side_effect=[first, second, first, FetchError('secret')]) as fetch:
            connection = http.client.HTTPConnection(*self.address, timeout=5)
            try:
                connection.request('GET', '/sub/' + token)
                response = connection.getresponse(); self.assertEqual(response.status, 200)
                self.assertEqual([node['name'] for node in yaml.safe_load(response.read())['proxies']], ['First', 'Second'])
                connection.request('GET', '/sub/' + token)
                response = connection.getresponse(); self.assertEqual(response.status, 400)
                self.assertEqual(json.loads(response.read()), {'error':'subscription_unavailable'})
            finally:
                connection.close()
        self.assertEqual([call.args[0] for call in fetch.call_args_list], payload['urls'] * 2)
        self.assertEqual(fetch.call_args_list[0].kwargs['deadline'], fetch.call_args_list[1].kwargs['deadline'])

    def test_v3_refresh_limits_total_source_size(self):
        import base64
        payload = {'version':3, 'urls':['https://one.example/sub', 'https://two.example/sub'], 'preset':'global', 'options':{}}
        token = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip('=')
        with patch('app.fetch_subscription', return_value=b'x' * 1100000):
            connection = http.client.HTTPConnection(*self.address, timeout=5)
            try:
                connection.request('GET', '/sub/' + token)
                response = connection.getresponse(); self.assertEqual(response.status, 400)
                self.assertEqual(json.loads(response.read()), {'error':'subscription_unavailable'})
            finally:
                connection.close()

    def test_v3_keeps_node_identity_when_sources_change_order(self):
        import base64
        import yaml
        from app import parse_nodes
        source_a = 'proxies: [{name: A, type: socks5, server: 192.0.2.1, port: 1080}]'
        source_b = 'proxies: [{name: B, type: socks5, server: 192.0.2.2, port: 1080}]'
        node_a = parse_nodes([source_a, source_b])[0]['_node_id']
        payload = {'version':3, 'urls':['https://one.example/sub', 'https://two.example/sub'], 'preset':'global', 'options':{'node_renames_by_id':[{'node_id':node_a, 'name':'Renamed'}]}}
        token = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip('=')
        with patch('app.fetch_subscription', side_effect=[source_b.encode(), source_a.encode()]):
            connection = http.client.HTTPConnection(*self.address, timeout=5)
            try:
                connection.request('GET', '/sub/' + token)
                response = connection.getresponse(); self.assertEqual(response.status, 200)
                nodes = yaml.safe_load(response.read())['proxies']
                self.assertEqual([(node['name'], node['server']) for node in nodes], [('B', '192.0.2.2'), ('Renamed', '192.0.2.1')])
            finally:
                connection.close()

    def test_stateless_subscription_failures_are_redacted(self):
        import base64
        raw = json.dumps({'version':1, 'url':'https://example.com/?token=secret', 'preset':'global', 'options':{}}).encode()
        token = base64.urlsafe_b64encode(raw).decode().rstrip('=')
        connection = http.client.HTTPConnection(*self.address, timeout=3)
        try:
            with patch('app.fetch_subscription', side_effect=ValueError('secret')):
                connection.request('GET', '/sub/' + token)
                response = connection.getresponse()
                self.assertEqual(response.status, 400)
                self.assertEqual(json.loads(response.read()), {'error':'subscription_unavailable'})
        finally:
            connection.close()

    def test_short_link_create_and_refresh(self):
        import base64
        import os
        from pathlib import Path
        import tempfile
        import yaml
        from short_links import ShortLinkStore
        raw = json.dumps({'version':1, 'url':'https://example.com/sub?token=secret', 'preset':'global', 'options':{}}).encode()
        token = base64.urlsafe_b64encode(raw).decode().rstrip('=')
        with tempfile.TemporaryDirectory() as directory:
            key = Path(directory) / 'key'
            key.write_bytes(os.urandom(32))
            store = ShortLinkStore(directory, key)
            with patch('app.short_store', store), patch('app.fetch_subscription', return_value=b'proxies: [{name: A, type: socks5, server: 192.0.2.1, port: 1080}]'):
                connection = http.client.HTTPConnection(*self.address, timeout=3)
                try:
                    connection.request('POST', '/api/short-link', body=json.dumps({'token':token}), headers={'Content-Type':'application/json'})
                    response = connection.getresponse()
                    self.assertEqual(response.status, 200)
                    identifier = json.loads(response.read())['id']
                    connection.request('GET', '/s/' + identifier)
                    response = connection.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(yaml.safe_load(response.read())['proxies'][0]['name'], 'A')
                finally:
                    connection.close()

    def test_managed_short_link_revocation(self):
        import base64
        import os
        import tempfile
        from pathlib import Path
        from short_links import ShortLinkStore
        raw = json.dumps({'version':1, 'url':'https://example.com/sub', 'preset':'global', 'options':{}}).encode()
        token = base64.urlsafe_b64encode(raw).decode().rstrip('=')
        with tempfile.TemporaryDirectory() as directory:
            key = Path(directory) / 'key'; key.write_bytes(os.urandom(32))
            store = ShortLinkStore(directory, key)
            with patch('app.short_store', store), patch('app.fetch_subscription', return_value=b'proxies: [{name: A, type: socks5, server: 192.0.2.1, port: 1080}]'):
                connection = http.client.HTTPConnection(*self.address, timeout=3)
                try:
                    headers = {'Content-Type':'application/json'}
                    connection.request('POST', '/api/short-link', json.dumps({'token':token, 'managed':True}), headers)
                    response = connection.getresponse(); self.assertEqual(response.status, 200)
                    created = json.loads(response.read())
                    for secret, expected in [('A' * 43, 400), (created['revoke_key'], 200)]:
                        connection.request('POST', '/api/short-link-revoke', json.dumps({'id':created['id'], 'revoke_key':secret}), headers)
                        response = connection.getresponse(); self.assertEqual(response.status, expected); response.read()
                    connection.request('GET', '/s/' + created['id'])
                    response = connection.getresponse(); self.assertEqual(response.status, 400); response.read()
                finally:
                    connection.close()

    def test_v2_refresh_keeps_node_references_after_reordering(self):
        import base64
        import yaml
        from app import parse_nodes
        first = 'proxies: [{name: Entry, type: socks5, server: 192.0.2.1, port: 1080}, {name: Exit, type: socks5, server: 192.0.2.2, port: 1080}, {name: Excluded, type: socks5, server: 192.0.2.3, port: 1080}]'
        second = 'proxies: [{name: New, type: socks5, server: 192.0.2.4, port: 1080}, {name: Excluded, type: socks5, server: 192.0.2.3, port: 1080}, {name: Exit, type: socks5, server: 192.0.2.2, port: 1080}, {name: Entry, type: socks5, server: 192.0.2.1, port: 1080}]'
        nodes = parse_nodes(first)
        options = {'excluded_node_ids':[nodes[2]['_node_id']], 'node_renames_by_id':[{'node_id':nodes[0]['_node_id'], 'name':'Renamed'}], 'custom_node_groups':[{'name':'EntryGroup','mode':'select','node_ids':[nodes[0]['_node_id']]}], 'proxy_chains':[{'name':'Chain','hops':['EntryGroup','Exit'],'hop_refs':[{'group':'EntryGroup'}, {'node_id':nodes[1]['_node_id']}]}]}
        raw = json.dumps({'version':2, 'url':'https://example.com/sub', 'preset':'full', 'options':options}).encode()
        token = base64.urlsafe_b64encode(raw).decode().rstrip('=')
        with patch('app.fetch_subscription', side_effect=[second.encode(), first.replace('192.0.2.2', '192.0.2.9').encode()]):
            for expected in (200, 400):
                connection = http.client.HTTPConnection(*self.address, timeout=5)
                try:
                    connection.request('GET', '/sub/' + token)
                    response = connection.getresponse()
                    self.assertEqual(response.status, expected)
                    result = response.read()
                    if expected == 200:
                        config = yaml.safe_load(result)
                        groups = {group['name']: group for group in config['proxy-groups']}
                        self.assertEqual(groups['EntryGroup']['proxies'], ['Renamed'])
                        self.assertTrue(any(node.get('dialer-proxy') and node['server'] == '192.0.2.2' for node in config['proxies']))
                        self.assertFalse(any(node['server'] == '192.0.2.3' for node in config['proxies']))
                        self.assertTrue(any(node['server'] == '192.0.2.4' for node in config['proxies']))
                    else:
                        self.assertEqual(json.loads(result), {'error':'subscription_unavailable'})
                finally:
                    connection.close()


if __name__ == "__main__":
    unittest.main()
