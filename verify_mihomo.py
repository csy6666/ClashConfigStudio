"""Validate generated configurations using an explicitly supplied Mihomo binary."""
import argparse
import contextlib
import http.client
import pathlib
import select
import socket
import socketserver
import subprocess
import tempfile
import threading
import time

import yaml

from app import generate, parse_nodes


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class Connect(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(5)
        data = b""
        while b"\r\n\r\n" not in data and len(data) < 8192:
            part = self.request.recv(1)
            if not part:
                return
            data += part
        if not data.startswith(b"CONNECT "):
            return
        host, port = data.split(b"\r\n", 1)[0].decode().split()[1].rsplit(":", 1)
        address = (host, int(port))
        self.server.events.append(address)
        with socket.create_connection(address, timeout=3) as upstream:
            self.request.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            while True:
                ready, _, _ = select.select([self.request, upstream], [], [], 4)
                if not ready:
                    return
                for source in ready:
                    try:
                        chunk = source.recv(65536)
                        if not chunk:
                            return
                        (upstream if source is self.request else self.request).sendall(chunk)
                    except OSError:
                        return


class Target(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.recv(8192)
        self.request.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 8\r\nConnection: close\r\n\r\nchain-ok")


@contextlib.contextmanager
def listener(handler):
    server = Server(("127.0.0.1", 0), handler)
    server.events = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


def verify_chain_traffic(binary, root):
    with contextlib.ExitStack() as stack:
        entry, exit_proxy = [stack.enter_context(listener(Connect)) for _ in range(2)]
        target = stack.enter_context(listener(Target))
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        source = {"proxies": [{"name": name, "type": "http", "server": "127.0.0.1", "port": server.server_address[1]} for name, server in (("Entry", entry), ("Exit", exit_proxy))]}
        content = yaml.safe_dump(source)
        nodes = parse_nodes(content)
        chain = {"name": "Chain", "hops": ["Entry", "Exit"], "hop_refs": [{"node_id": node["_node_id"]} for node in nodes]}
        config = yaml.safe_load(generate({"mode": "nodes", "preset": "full", "content": content, "options": {"proxy_chains": [chain], "port": port}}))
        # Force this loopback-only request through the generated chain.
        config["rules"] = ["MATCH,Chain"]
        config.pop("dns", None)
        path = root / "traffic.yaml"
        path.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
        process = subprocess.Popen([binary, "-d", str(root), "-f", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=.1):
                        break
                except OSError:
                    if process.poll() is not None:
                        raise AssertionError("Mihomo exited before opening the proxy listener")
                    time.sleep(.05)
            else:
                raise AssertionError("Mihomo proxy listener did not start")
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                connection.request("GET", f"http://127.0.0.1:{target.server_address[1]}/proof")
                if connection.getresponse().read() != b"chain-ok":
                    raise AssertionError("Unexpected response from loopback target")
            finally:
                connection.close()
            if exit_proxy.server_address not in entry.events or target.server_address not in exit_proxy.events:
                raise AssertionError("Request did not traverse both proxy hops")
            print("PASS chain-loopback-tcp")
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mihomo", required=True, help="Path to Mihomo executable")
    args = parser.parse_args()
    binary = str(pathlib.Path(args.mihomo).resolve(strict=True))
    content = """proxies:
  - {name: Entry, type: socks5, server: 192.0.2.1, port: 1080}
  - {name: Exit, type: socks5, server: 192.0.2.2, port: 1080}
  - {name: Edge, type: vless, server: origin.example.com, port: 443, uuid: 00000000-0000-0000-0000-000000000000, tls: true, network: ws, ws-opts: {path: /ws}}
"""
    nodes = parse_nodes(content)
    chain = {"name": "Chain", "hops": ["Entry", "Exit"], "hop_refs": [{"node_id": node["_node_id"]} for node in nodes[:2]]}
    cases = {
        "empty-global": {"mode": "template", "preset": "global"},
        "nodes-global": {"mode": "nodes", "preset": "global", "content": content},
        "ordered-custom-icons": {"mode":"template", "preset":"custom", "options":{"services":["Telegram"], "service_order":["Telegram"], "regions":[], "include_ads":True, "include_geo":True, "include_c_trader":True, "include_mt5":True, "rule_order":["Telegram", "cTrader", "Pepperstone MT5", "广告拦截", "地理分流"], "custom_icons":[{"group":"Telegram", "url":"https://example.com/icon.png"}]}},
        "full-chain": {"mode": "nodes", "preset": "full", "content": content, "options": {"proxy_chains": [chain]}},
        "endpoint-group": {"mode": "nodes", "preset": "full", "content": content, "options": {"endpoint_overrides": [{"node_ids": [nodes[2]["_node_id"]], "addresses": ["192.0.2.10", "192.0.2.11"], "mode": "expand"}], "custom_node_groups": [{"name": "Edges", "node_ids": [nodes[2]["_node_id"]], "mode": "select"}]}},
    }
    with tempfile.TemporaryDirectory(prefix="clashstudio-mihomo-check-") as directory:
        root = pathlib.Path(directory)
        for name, payload in cases.items():
            config = root / (name + ".yaml")
            config.write_bytes(generate(payload))
            result = subprocess.run([binary, "-t", "-d", str(root), "-f", str(config)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
            if result.returncode:
                print(f"FAIL {name}: {result.stdout}\n{result.stderr}")
                raise SystemExit(1)
            print(f"PASS {name}")
        verify_chain_traffic(binary, root)


if __name__ == "__main__":
    main()
