import socket
import socketserver
import threading

import pytest

from agents.egress_proxy import ProxyServer, host_allowed, load_hosts


class EchoHandler(socketserver.BaseRequestHandler):
    def handle(self):
        while True:
            data = self.request.recv(4096)
            if not data:
                return
            self.request.sendall(data)


@pytest.fixture()
def echo_port():
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), EchoHandler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


def test_host_allowed_exact_only():
    allowed = {"EXEMPLO.COM", "console.EXEMPLO.COM"}
    assert host_allowed("EXEMPLO.COM", allowed)
    assert host_allowed("EXEMPLO.COM.", allowed)
    assert not host_allowed("sub.EXEMPLO.COM", allowed)


def test_load_hosts_ignores_comments(tmp_path):
    path = tmp_path / "hosts.txt"
    path.write_text("# x\nEXEMPLO.COM\n\nconsole.EXEMPLO.COM\n", encoding="utf-8")
    assert load_hosts(path) == {"EXEMPLO.COM", "console.EXEMPLO.COM"}


def _connect_request(port, target, host="127.0.0.1"):
    sock = socket.create_connection(("127.0.0.1", port), timeout=5)
    sock.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(1024)
        if not chunk:
            break
        data += chunk
    return sock, data


def test_connect_tunnel_allowed(echo_port):
    proxy = ProxyServer(("127.0.0.1", 0), {"127.0.0.1"}, allowed_ports=(echo_port,))
    thread = threading.Thread(target=proxy.serve_forever, daemon=True)
    thread.start()
    try:
        sock, head = _connect_request(proxy.server_address[1],
                                      f"127.0.0.1:{echo_port}")
        assert b"200 Connection Established" in head
        sock.sendall(b"ping")
        assert sock.recv(4) == b"ping"
        sock.close()
    finally:
        proxy.shutdown()
        proxy.server_close()


def test_connect_host_denied(echo_port):
    proxy = ProxyServer(("127.0.0.1", 0), {"EXEMPLO.COM"}, allowed_ports=(echo_port,))
    thread = threading.Thread(target=proxy.serve_forever, daemon=True)
    thread.start()
    try:
        sock, head = _connect_request(proxy.server_address[1],
                                      f"127.0.0.1:{echo_port}")
        assert b"403 host-denied" in head
        sock.close()
    finally:
        proxy.shutdown()
        proxy.server_close()


def test_connect_port_denied(echo_port):
    proxy = ProxyServer(("127.0.0.1", 0), {"127.0.0.1"}, allowed_ports=(443,))
    thread = threading.Thread(target=proxy.serve_forever, daemon=True)
    thread.start()
    try:
        sock, head = _connect_request(proxy.server_address[1],
                                      f"127.0.0.1:{echo_port}")
        assert b"403 port-denied" in head
        sock.close()
    finally:
        proxy.shutdown()
        proxy.server_close()
