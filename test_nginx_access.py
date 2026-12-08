"""Exercise the documented reverse proxy with a real Nginx and temporary TLS key."""
import base64
import http.client
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


NGINX = shutil.which('nginx')
OPENSSL = shutil.which('openssl')


class Backend(BaseHTTPRequestHandler):
    def do_GET(self):
        self.reply()

    def do_POST(self):
        self.reply()

    def reply(self):
        body = ('authorization=' + str(self.headers.get('Authorization'))).encode()
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@unittest.skipUnless(NGINX and OPENSSL, 'requires nginx and openssl')
class NginxAccessTests(unittest.TestCase):
    def test_basic_auth_and_public_subscription_reads(self):
        backend = ThreadingHTTPServer(('127.0.0.1', 0), Backend)
        thread = threading.Thread(target=backend.serve_forever, daemon=True)
        thread.start()
        with tempfile.TemporaryDirectory(prefix='studio-nginx-') as directory:
            root = Path(directory)
            root.chmod(0o755)
            cert, key, passwords = root / 'cert.pem', root / 'key.pem', root / 'htpasswd'
            subprocess.run([OPENSSL, 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1', '-subj', '/CN=localhost', '-keyout', str(key), '-out', str(cert)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            hashed = subprocess.check_output([OPENSSL, 'passwd', '-apr1', '-stdin'], input=b'test-password\n').decode().strip()
            passwords.write_text('test:' + hashed + '\n', encoding='utf-8')
            with socket.socket() as probe:
                probe.bind(('127.0.0.1', 0))
                port = probe.getsockname()[1]
            site = Path(__file__).with_name('nginx.example.conf').read_text(encoding='utf-8')
            site = site.replace('listen 443 ssl;', f'listen 127.0.0.1:{port} ssl;')
            site = site.replace('/etc/letsencrypt/live/studio.example.com/fullchain.pem', str(cert)).replace('/etc/letsencrypt/live/studio.example.com/privkey.pem', str(key))
            site = site.replace('/etc/clash-config-studio/htpasswd', str(passwords))
            site = site.replace('127.0.0.1:8081', f'127.0.0.1:{backend.server_port}')
            site = site.replace('rate=10r/m', 'rate=1000r/s')
            config = root / 'nginx.conf'
            config.write_text(f'pid {root / "nginx.pid"};\nerror_log stderr;\nevents {{}}\nhttp {{\n{site}\n}}\n', encoding='utf-8')
            try:
                subprocess.run([NGINX, '-t', '-p', str(root), '-c', str(config)], check=True, capture_output=True)
                process = subprocess.Popen([NGINX, '-p', str(root), '-c', str(config), '-g', 'daemon off;'], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                try:
                    for _ in range(50):
                        try:
                            with socket.create_connection(('127.0.0.1', port), timeout=.2):
                                break
                        except OSError:
                            if process.poll() is not None:
                                raise AssertionError(process.stderr.read().decode(errors='replace'))
                            time.sleep(.1)
                    else:
                        self.fail('Nginx did not start')
                    def request(method, path, auth=None):
                        conn = http.client.HTTPSConnection('127.0.0.1', port, context=ssl._create_unverified_context(), timeout=5)
                        headers = {'Host': 'studio.example.com'}
                        if auth:
                            headers['Authorization'] = 'Basic ' + base64.b64encode(auth.encode()).decode()
                        try:
                            conn.request(method, path, headers=headers)
                            response = conn.getresponse()
                            return response.status, response.read()
                        finally:
                            conn.close()
                    for path in ('/', '/app.js', '/api/options', '/api/diagnose', '/healthz'):
                        with self.subTest(path=path):
                            self.assertEqual(request('GET', path)[0], 401)
                            self.assertEqual(request('GET', path, 'test:wrong')[0], 401)
                            self.assertEqual(request('GET', path, 'test:test-password'), (200, b'authorization=None'))
                    self.assertEqual(request('POST', '/api/generate')[0], 401)
                    self.assertEqual(request('POST', '/api/generate', 'test:test-password'), (200, b'authorization=None'))
                    for path in ('/s/abc_DEF-123', '/sub/abc_DEF-123'):
                        self.assertEqual(request('GET', path), (200, b'authorization=None'))
                        self.assertEqual(request('POST', path)[0], 403)
                    for path in ('/s/', '/s/a/b', '/sub/a.json', '/s/%2e%2e/api/options'):
                        self.assertEqual(request('GET', path)[0], 401)
                finally:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                    process.stderr.close()
            finally:
                backend.shutdown()
                backend.server_close()
                thread.join(timeout=3)


if __name__ == '__main__':
    unittest.main()
