"""Bounded HTTPS subscription fetcher with DNS-pinned public destinations."""
import concurrent.futures
import http.client
import ipaddress
import socket
import ssl
import threading
import time
from urllib.parse import urljoin, urlsplit, urlunsplit

MAX_BYTES = 1500000
TIMEOUT = 12
MAX_REDIRECTS = 3
_fetch_slots = threading.BoundedSemaphore(2)
_dns_slots = threading.BoundedSemaphore(4)
_dns_pool = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="subscription-dns")
_tls = ssl.create_default_context()


class FetchError(ValueError):
    pass


def remaining(deadline):
    timeout = deadline - time.monotonic()
    if timeout <= 0:
        raise FetchError("subscription request timed out")
    return timeout


def validate_url(url):
    if not isinstance(url, str) or not 1 <= len(url) <= 4096 or any(ord(char) < 33 or ord(char) > 126 for char in url):
        raise FetchError("invalid subscription URL")
    try:
        parsed = urlsplit(url)
        if parsed.scheme.lower() != "https" or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.fragment or parsed.port not in (None, 443):
            raise ValueError()
    except ValueError:
        raise FetchError("invalid subscription URL") from None
    return parsed


def resolve_public(host, deadline):
    remaining(deadline)
    if not _dns_slots.acquire(blocking=False):
        raise FetchError("subscription DNS is busy")
    try:
        future = _dns_pool.submit(socket.getaddrinfo, host, 443, 0, socket.SOCK_STREAM)
    except BaseException:
        _dns_slots.release()
        raise
    future.add_done_callback(lambda unused: _dns_slots.release())
    try:
        results = future.result(timeout=remaining(deadline))
    except (OSError, concurrent.futures.TimeoutError):
        raise FetchError("subscription DNS lookup failed") from None
    addresses = []
    for family, socktype, protocol, _, address in results:
        if family not in (socket.AF_INET, socket.AF_INET6) or socktype != socket.SOCK_STREAM:
            continue
        try:
            ip = ipaddress.ip_address(address[0])
        except ValueError:
            raise FetchError("invalid subscription DNS response") from None
        if not ip.is_global or (family == socket.AF_INET6 and address[3] != 0):
            raise FetchError("subscription destination is not public")
        candidate = (family, socktype, protocol, address)
        if candidate not in addresses:
            addresses.append(candidate)
    if not addresses:
        raise FetchError("subscription DNS has no public address")
    return addresses


def _expire_socket(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, destination, deadline):
        super().__init__(host, port=443, timeout=remaining(deadline), context=_tls)
        self.destination = destination
        self.deadline = deadline

    def connect(self):
        family, socktype, protocol, address = self.destination
        raw = socket.socket(family, socktype, protocol)
        watchdog = threading.Timer(remaining(self.deadline), _expire_socket, args=(raw,))
        watchdog.daemon = True
        watchdog.start()
        try:
            raw.settimeout(remaining(self.deadline))
            raw.connect(address)
            remaining(self.deadline)
            # Keep the same socket object under the deadline watchdog during TLS.
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host, do_handshake_on_connect=False)
            watchdog.cancel()
            watchdog = threading.Timer(remaining(self.deadline), _expire_socket, args=(self.sock,))
            watchdog.daemon = True
            watchdog.start()
            self.sock.settimeout(remaining(self.deadline))
            self.sock.do_handshake()
            remaining(self.deadline)
        except BaseException:
            if self.sock is not None:
                self.sock.close()
                self.sock = None
            else:
                raw.close()
            raise
        finally:
            watchdog.cancel()


def fetch_subscription(url, *, deadline=None):
    if not _fetch_slots.acquire(blocking=False):
        raise FetchError("subscription fetch is busy")
    try:
        deadline = min(deadline, time.monotonic() + TIMEOUT) if deadline is not None else time.monotonic() + TIMEOUT
        for hop in range(MAX_REDIRECTS + 1):
            parsed = validate_url(url)
            addresses = resolve_public(parsed.hostname, deadline)
            last_error = None
            for destination in addresses:
                conn = PinnedHTTPSConnection(parsed.hostname, destination, deadline)
                response = None
                watchdog = None
                try:
                    path = urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
                    conn.request("GET", path, headers={"User-Agent": "ClashConfigStudio/1.0", "Accept-Encoding": "identity", "Connection": "close"})
                    sock = conn.sock
                    sock.settimeout(remaining(deadline))
                    watchdog = threading.Timer(remaining(deadline), _expire_socket, args=(sock,))
                    watchdog.daemon = True
                    watchdog.start()
                    response = http.client.HTTPResponse(sock, method="GET")
                    response.begin()
                    if response.status in {301, 302, 303, 307, 308}:
                        location = response.getheader("Location")
                        if not location or hop == MAX_REDIRECTS:
                            raise FetchError("invalid subscription redirect")
                        url = urljoin(url, location)
                        break
                    if response.status != 200 or response.getheader("Content-Encoding", "identity").lower() != "identity":
                        raise FetchError("subscription request failed")
                    length = response.getheader("Content-Length")
                    if length is not None and (not length.isascii() or not length.isdigit() or int(length) > MAX_BYTES):
                        raise FetchError("subscription response too large")
                    chunks = []
                    size = 0
                    while True:
                        sock.settimeout(remaining(deadline))
                        part = response.read1(min(65536, MAX_BYTES + 1 - size))
                        if not part:
                            remaining(deadline)
                            if length is not None and size != int(length):
                                raise FetchError("truncated subscription response")
                            return b"".join(chunks)
                        chunks.append(part)
                        size += len(part)
                        if size > MAX_BYTES:
                            raise FetchError("subscription response too large")
                except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
                    last_error = exc
                finally:
                    if watchdog is not None:
                        watchdog.cancel()
                    if response is not None:
                        response.close()
                    conn.close()
            else:
                raise FetchError("subscription connection failed") from last_error
        raise FetchError("invalid subscription redirect")
    finally:
        _fetch_slots.release()
