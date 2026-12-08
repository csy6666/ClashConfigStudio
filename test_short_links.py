import base64
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import closing

from short_links import ShortLinkStore


class ShortLinkTests(unittest.TestCase):
    def test_managed_links_require_secret_and_preserve_legacy_records(self):
        import hashlib
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key = root / 'key'; key.write_bytes(os.urandom(32))
            token = base64.urlsafe_b64encode(json.dumps({'version':2, 'url':'https://example.com/sub', 'preset':'global', 'options':{}}).encode()).decode().rstrip('=')
            with closing(sqlite3.connect(root / 'links.sqlite3')) as db:
                db.execute('CREATE TABLE links (id TEXT PRIMARY KEY, nonce BLOB NOT NULL, ciphertext BLOB NOT NULL)')
            store = ShortLinkStore(root, key)
            legacy = store.create(token)
            identifier, secret = store.create_managed(token)
            with closing(sqlite3.connect(root / 'links.sqlite3')) as db:
                row = db.execute('SELECT key_hash FROM link_revocations WHERE id = ?', (identifier,)).fetchone()
            self.assertEqual(row[0], hashlib.sha256(secret.encode()).digest())
            self.assertNotIn(secret.encode(), row[0])
            with self.assertRaises(ValueError): store.revoke(identifier, 'A' * 43)
            with self.assertRaises(ValueError): store.revoke(legacy, secret)
            self.assertEqual(store.resolve(identifier), token)
            self.assertEqual(store.resolve(legacy), token)
            store.revoke(identifier, secret)
            with self.assertRaises(ValueError): store.resolve(identifier)
            with self.assertRaises(ValueError): store.revoke(identifier, secret)
            self.assertEqual(store.resolve(legacy), token)

    def test_mapping_is_encrypted_and_survives_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key = root / 'key'
            key.write_bytes(os.urandom(32))
            payload = {'version': 2, 'url': 'https://example.com/sub?token=secret', 'preset': 'global', 'options': {}}
            token = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip('=')
            store = ShortLinkStore(root, key)
            identifier = store.create(token)
            self.assertEqual(ShortLinkStore(root, key).resolve(identifier), token)
            with closing(sqlite3.connect(root / 'links.sqlite3')) as db:
                row = db.execute('SELECT nonce, ciphertext FROM links').fetchone()
            self.assertNotIn(b'secret', b''.join(row))
            self.assertNotIn(token.encode(), b''.join(row))
            with self.assertRaises(ValueError):
                store.resolve('invalid')
            with self.assertRaises(ValueError):
                store.create('invalid')


if __name__ == '__main__':
    unittest.main()
