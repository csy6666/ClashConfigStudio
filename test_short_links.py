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
