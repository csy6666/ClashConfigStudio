import base64
import contextlib
import datetime
import http.client
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
import yaml

import app
import source_fetch
from short_links import ShortLinkStore
from verify_mihomo import Connect, Target, listener


class ProviderHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = self.server.sources.get(self.path)
        if body is None:
            self.send_response(503)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header('Content-Type', 'application/yaml')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class SubscriptionIntegrationTests(unittest.TestCase):
    def check_downloaded_config_traffic(self, binary, root, connection, provider, headers):
        with contextlib.ExitStack() as stack:
            upstream = stack.enter_context(listener(Connect))
            other = stack.enter_context(listener(Connect))
            target = stack.enter_context(listener(Target))
            with socket.socket() as probe:
                probe.bind(('127.0.0.1', 0))
                mixed_port = probe.getsockname()[1]
            original = provider.sources.copy()
            try:
                provider.sources['/one'] = yaml.safe_dump({'proxies':[{'name':'Entry', 'type':'http', 'server':'127.0.0.1', 'port':upstream.server_address[1]}]}).encode()
                provider.sources['/two'] = yaml.safe_dump({'proxies':[{'name':'Other', 'type':'http', 'server':'127.0.0.1', 'port':other.server_address[1]}]}).encode()
                payload = {'version':3, 'urls':['https://one.test/one', 'https://two.test/two'], 'preset':'global', 'options':{'port':mixed_port}}
                token = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip('=')
                connection.request('POST', '/api/short-link', json.dumps({'token':token, 'managed':True}), headers)
                response = connection.getresponse(); self.assertEqual(response.status, 200)
                link = json.loads(response.read())
                connection.request('GET', '/s/' + link['id'])
                response = connection.getresponse(); self.assertEqual(response.status, 200)
                output = response.read()
                config = yaml.safe_load(output)
                self.assertEqual(config['rules'], ['MATCH,节点选择'])
                self.assertEqual(config['proxy-groups'][0]['proxies'], ['Entry', 'Other', 'DIRECT'])
                self.assertEqual(config['mixed-port'], mixed_port)
                # This request and every proxy hop are numeric loopback addresses, so DNS is
                # irrelevant. Omitting the generated GeoSite-dependent DNS policy keeps the
                # isolated core test independent of external geodata downloads.
                config.pop('dns', None)
                path = root / 'downloaded-traffic.yaml'
                path.write_text(yaml.safe_dump(config, allow_unicode=True), encoding='utf-8')
                log = tempfile.TemporaryFile()
                process = subprocess.Popen([binary, '-d', str(root), '-f', str(path)], stdout=log, stderr=subprocess.STDOUT)
                try:
                    for _ in range(400):
                        try:
                            with socket.create_connection(('127.0.0.1', mixed_port), timeout=.1): break
                        except OSError:
                            if process.poll() is not None: raise AssertionError('Mihomo exited before opening the listener')
                            time.sleep(.05)
                    else:
                        log.seek(0)
                        raise AssertionError('Mihomo proxy listener did not start: ' + log.read().decode('utf-8', errors='replace')[-2000:])
                    request = http.client.HTTPConnection('127.0.0.1', mixed_port, timeout=5)
                    try:
                        request.request('GET', f'http://127.0.0.1:{target.server_address[1]}/proof')
                        self.assertEqual(request.getresponse().read(), b'chain-ok')
                    finally: request.close()
                    self.assertIn(target.server_address, upstream.events)
                finally:
                    process.terminate()
                    try: process.wait(timeout=5)
                    except subprocess.TimeoutExpired: process.kill(); process.wait()
                    log.close()
            finally:
                provider.sources = original

    def test_tls_provider_refresh_and_managed_short_link_lifecycle(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'one.test')])
            now = datetime.datetime.now(datetime.timezone.utc)
            certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                .public_key(private_key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - datetime.timedelta(minutes=1)).not_valid_after(now + datetime.timedelta(days=1))
                .add_extension(x509.SubjectAlternativeName([x509.DNSName('one.test'), x509.DNSName('two.test')]), critical=False)
                .sign(private_key, hashes.SHA256()))
            cert_path, private_path = root / 'cert.pem', root / 'tls.key'
            cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
            private_path.write_bytes(private_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert_path, private_path)
            provider = ThreadingHTTPServer(('127.0.0.1', 0), ProviderHandler)
            provider.socket = context.wrap_socket(provider.socket, server_side=True)
            provider.sources = {
                '/one': b'proxies: [{name: One, type: socks5, server: 192.0.2.1, port: 1080}]',
                '/two': b'proxies: [{name: Two, type: socks5, server: 192.0.2.2, port: 1080}]',
            }
            store_key = root / 'store.key'; store_key.write_bytes(os.urandom(32))
            store = ShortLinkStore(root, store_key)
            server = app.LimitedHTTPServer(('127.0.0.1', 0), app.Handler)
            threads = [threading.Thread(target=instance.serve_forever, daemon=True) for instance in (provider, server)]
            for thread in threads: thread.start()
            try:
                def resolve(host, deadline):
                    self.assertIn(host, ('one.test', 'two.test'))
                    source_fetch.remaining(deadline)
                    return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, provider.server_address)]
                trusted = ssl.create_default_context(cafile=str(cert_path))
                payload = {'version':3, 'urls':['https://one.test/one', 'https://two.test/two'], 'preset':'global', 'options':{}}
                token = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip('=')
                connection = http.client.HTTPConnection(*server.server_address, timeout=8)
                with patch.object(source_fetch, 'resolve_public', side_effect=resolve), patch.object(source_fetch, '_tls', trusted), patch.object(app, 'short_store', store):
                    try:
                        headers = {'Content-Type':'application/json'}
                        connection.request('POST', '/api/short-link', json.dumps({'token':token, 'managed':True}), headers)
                        response = connection.getresponse(); self.assertEqual(response.status, 200)
                        created = json.loads(response.read())
                        connection.request('GET', '/s/' + created['id'])
                        response = connection.getresponse(); self.assertEqual(response.status, 200)
                        output = response.read()
                        self.assertEqual([node['name'] for node in yaml.safe_load(output)['proxies']], ['One', 'Two'])
                        binary = os.environ.get('CLASHSTUDIO_MIHOMO')
                        if binary:
                            # Validate the downloaded structure with its network-dependent
                            # DNS section removed; the following test exercises real TCP traffic.
                            generated = yaml.safe_load(output)
                            generated.pop('dns', None)
                            config = root / 'generated.yaml'
                            config.write_text(yaml.safe_dump(generated, allow_unicode=True), encoding='utf-8')
                            result = subprocess.run([binary, '-t', '-d', str(root), '-f', str(config)], capture_output=True, timeout=30)
                            self.assertEqual(result.returncode, 0, result.stderr.decode('utf-8', errors='replace'))
                            self.check_downloaded_config_traffic(binary, root, connection, provider, headers)
                        provider.sources['/two'] = b'proxies: [{name: Changed, type: socks5, server: 192.0.2.3, port: 1080}]'
                        connection.request('GET', '/s/' + created['id'])
                        response = connection.getresponse(); self.assertEqual(response.status, 200)
                        self.assertEqual([node['name'] for node in yaml.safe_load(response.read())['proxies']], ['One', 'Changed'])
                        del provider.sources['/two']
                        connection.request('GET', '/s/' + created['id'])
                        response = connection.getresponse(); self.assertEqual(response.status, 400)
                        self.assertEqual(json.loads(response.read()), {'error':'subscription_unavailable'})
                        connection.request('POST', '/api/short-link-revoke', json.dumps({'id':created['id'], 'revoke_key':created['revoke_key']}), headers)
                        response = connection.getresponse(); self.assertEqual(response.status, 200); response.read()
                        connection.request('GET', '/s/' + created['id'])
                        response = connection.getresponse(); self.assertEqual(response.status, 400); response.read()
                    finally:
                        connection.close()
            finally:
                for instance in (server, provider):
                    instance.shutdown(); instance.server_close()
                for thread in threads: thread.join(timeout=3)


if __name__ == '__main__':
    unittest.main()
