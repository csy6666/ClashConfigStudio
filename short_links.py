"""Encrypted, opt-in mappings for subscription links."""
import os
import hashlib
import re
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from stateless_subscription import decode_link

MAX_LINKS = 10000


class ShortLinkStore:
    def __init__(self, directory, key_path):
        self.directory = Path(directory)
        key = Path(key_path).read_bytes()
        if len(key) != 32:
            raise ValueError("short link key must be 32 bytes")
        self.cipher = AESGCM(key)
        self.path = self.directory / "links.sqlite3"
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.execute("CREATE TABLE IF NOT EXISTS links (id TEXT PRIMARY KEY, nonce BLOB NOT NULL, ciphertext BLOB NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS link_revocations (id TEXT PRIMARY KEY, key_hash BLOB NOT NULL)")

    def create(self, token):
        return self._create(token, None)

    def create_managed(self, token):
        revoke_key = secrets.token_urlsafe(32)
        return self._create(token, hashlib.sha256(revoke_key.encode('ascii')).digest()), revoke_key

    def _create(self, token, revoke_hash):
        decode_link(token)
        identifier = secrets.token_urlsafe(16)
        nonce = os.urandom(12)
        ciphertext = self.cipher.encrypt(nonce, token.encode("ascii"), identifier.encode("ascii"))
        with closing(sqlite3.connect(self.path, timeout=10, isolation_level=None)) as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT count(*) FROM links").fetchone()[0] >= MAX_LINKS:
                raise ValueError("short link storage full")
            db.execute("INSERT INTO links VALUES (?, ?, ?)", (identifier, nonce, ciphertext))
            if revoke_hash is not None:
                db.execute("INSERT INTO link_revocations VALUES (?, ?)", (identifier, revoke_hash))
            db.execute("COMMIT")
        return identifier

    def revoke(self, identifier, revoke_key):
        if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9_-]{22}", identifier) or not isinstance(revoke_key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", revoke_key):
            raise ValueError("invalid revocation")
        candidate = hashlib.sha256(revoke_key.encode('ascii')).digest()
        with closing(sqlite3.connect(self.path, timeout=10, isolation_level=None)) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT key_hash FROM link_revocations WHERE id = ?", (identifier,)).fetchone()
            if row is None or not secrets.compare_digest(row[0], candidate):
                raise ValueError("invalid revocation")
            db.execute("DELETE FROM links WHERE id = ?", (identifier,))
            db.execute("DELETE FROM link_revocations WHERE id = ?", (identifier,))
            db.execute("COMMIT")

    def resolve(self, identifier):
        if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9_-]{22}", identifier):
            raise ValueError("invalid short link")
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            row = db.execute("SELECT nonce, ciphertext FROM links WHERE id = ?", (identifier,)).fetchone()
        if row is None:
            raise ValueError("unknown short link")
        return self.cipher.decrypt(row[0], row[1], identifier.encode("ascii")).decode("ascii")
