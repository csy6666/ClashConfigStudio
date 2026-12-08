import socket
import time
import unittest
import threading
from unittest.mock import Mock, patch

import source_fetch as fetcher


def dns_result(address):
    return (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (address, 443))


class FetchTests(unittest.TestCase):
    def test_shared_deadline_rejects_expired_fetch_before_dns(self):
        with patch.object(fetcher.socket, 'getaddrinfo') as lookup:
            with self.assertRaises(fetcher.FetchError):
                fetcher.fetch_subscription('https://example.com/sub', deadline=time.monotonic() - 1)
            lookup.assert_not_called()

    def test_url_rejects_unsafe_forms(self):
        for value in ("http://example.com/", "https://127.0.0.1:8443/", "https://user:pass@example.com/", "https://@example.com/", "https://example.com/#fragment", "https://example.com/\r\nX:bad"):
            with self.subTest(value=value), self.assertRaises(fetcher.FetchError):
                fetcher.validate_url(value)
        self.assertEqual(fetcher.validate_url("https://example.com/sub?token=x").hostname, "example.com")

    def test_dns_rejects_private_and_mixed_responses(self):
        for addresses in ([dns_result("127.0.0.1")], [dns_result("8.8.8.8"), dns_result("10.0.0.1")], [dns_result("198.18.0.1")]):
            with self.subTest(addresses=addresses), patch.object(fetcher.socket, "getaddrinfo", return_value=addresses), self.assertRaises(fetcher.FetchError):
                fetcher.resolve_public("example.com", time.monotonic() + 3)
        with patch.object(fetcher.socket, "getaddrinfo", return_value=[dns_result("8.8.8.8")]):
            self.assertEqual(fetcher.resolve_public("example.com", time.monotonic() + 3)[0][-1], ("8.8.8.8", 443))

    def test_connection_dials_pinned_ip_and_verifies_original_hostname(self):
        raw, secured = Mock(), Mock()
        destination = (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, ("8.8.8.8", 443))
        with patch.object(fetcher.socket, "socket", return_value=raw), patch.object(fetcher._tls, "wrap_socket", return_value=secured) as wrap:
            conn = fetcher.PinnedHTTPSConnection("example.com", destination, time.monotonic() + 2)
            conn.connect()
            raw.connect.assert_called_once_with(("8.8.8.8", 443))
            wrap.assert_called_once_with(raw, server_hostname="example.com", do_handshake_on_connect=False)
            secured.do_handshake.assert_called_once()
            self.assertIs(conn.sock, secured)

    def test_tls_handshake_is_interrupted_at_total_deadline(self):
        stopped = threading.Event()
        raw, secured = Mock(), Mock()
        secured.shutdown.side_effect = lambda unused: stopped.set()
        def interrupted_handshake():
            if not stopped.wait(2):
                raise AssertionError("deadline watchdog did not interrupt TLS")
            raise OSError("socket interrupted")
        secured.do_handshake.side_effect = interrupted_handshake
        destination = (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, ("8.8.8.8", 443))
        with patch.object(fetcher.socket, "socket", return_value=raw), patch.object(fetcher._tls, "wrap_socket", return_value=secured):
            conn = fetcher.PinnedHTTPSConnection("example.com", destination, time.monotonic() + .15)
            with self.assertRaises((fetcher.FetchError, OSError)):
                conn.connect()
            self.assertTrue(stopped.is_set())
            secured.close.assert_called_once()

    def test_redirect_to_private_destination_is_rejected(self):
        fake_connection = Mock()
        fake_response = Mock(status=302)
        fake_response.getheader.side_effect = lambda name, default=None: "https://127.0.0.1/private" if name == "Location" else default
        def lookup(host, *args):
            return [dns_result("127.0.0.1" if host == "127.0.0.1" else "8.8.8.8")]
        with patch.object(fetcher.socket, "getaddrinfo", side_effect=lookup), patch.object(fetcher, "PinnedHTTPSConnection", return_value=fake_connection) as connection, patch.object(fetcher.http.client, "HTTPResponse", return_value=fake_response):
            with self.assertRaises(fetcher.FetchError):
                fetcher.fetch_subscription("https://example.com/sub?token=secret")
            self.assertEqual(connection.call_count, 1)

    def test_truncated_response_is_rejected(self):
        fake_connection = Mock()
        fake_response = Mock(status=200)
        fake_response.getheader.side_effect = lambda name, default=None: "10" if name == "Content-Length" else default
        fake_response.read1.side_effect = [b"short", b""]
        with patch.object(fetcher.socket, "getaddrinfo", return_value=[dns_result("8.8.8.8")]), patch.object(fetcher, "PinnedHTTPSConnection", return_value=fake_connection), patch.object(fetcher.http.client, "HTTPResponse", return_value=fake_response):
            with self.assertRaises(fetcher.FetchError):
                fetcher.fetch_subscription("https://example.com/sub")

    def test_oversized_response_is_rejected(self):
        fake_connection = Mock()
        fake_response = Mock(status=200)
        fake_response.getheader.side_effect = lambda name, default=None: default
        fake_response.read1.return_value = b"x" * (fetcher.MAX_BYTES + 1)
        with patch.object(fetcher.socket, "getaddrinfo", return_value=[dns_result("8.8.8.8")]), patch.object(fetcher, "PinnedHTTPSConnection", return_value=fake_connection), patch.object(fetcher.http.client, "HTTPResponse", return_value=fake_response):
            with self.assertRaises(fetcher.FetchError):
                fetcher.fetch_subscription("https://example.com/sub")

    def test_total_deadline_interrupts_stalled_response(self):
        stopped = threading.Event()
        fake_connection = Mock()
        fake_connection.sock.shutdown.side_effect = lambda unused: stopped.set()
        fake_response = Mock(status=200)
        fake_response.getheader.side_effect = lambda name, default=None: default
        fake_response.read1.side_effect = lambda size: (stopped.wait(2) and b"")
        started = time.monotonic()
        with patch.object(fetcher, "TIMEOUT", .2), patch.object(fetcher.socket, "getaddrinfo", return_value=[dns_result("8.8.8.8")]), patch.object(fetcher, "PinnedHTTPSConnection", return_value=fake_connection), patch.object(fetcher.http.client, "HTTPResponse", return_value=fake_response):
            with self.assertRaises(fetcher.FetchError):
                fetcher.fetch_subscription("https://example.com/sub")
        self.assertLess(time.monotonic() - started, 1.5)


if __name__ == "__main__":
    unittest.main()
