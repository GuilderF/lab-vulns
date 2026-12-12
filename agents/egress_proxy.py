"""Proxy de egress com allowlist de hostnames (somente CONNECT/HTTPS).

Roda fora do netns, escuta no IP do veth do host. O netns só alcança este proxy.
Cada CONNECT tem o hostname validado contra /etc/vulnlab/scope_hosts.txt: nada
sai para host fora do snapshot, mesmo que a ferramenta peça.
"""
from __future__ import annotations

import argparse
import select
import socket
import socketserver
import sys
import time
from pathlib import Path

MAX_HEADER = 8192
CONNECT_TIMEOUT = 10
RELAY_TIMEOUT = 180
ALLOWED_PORTS = (443, 80)


def load_hosts(path: str | Path) -> set[str]:
    hosts = set()
    file = Path(path)
    if not file.is_file():
        return hosts
    for line in file.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip().lower().rstrip(".")
        if line and not line.startswith("#"):
            hosts.add(line)
    return hosts


def host_allowed(host: str, allowed: set[str]) -> bool:
    host = (host or "").strip("[]").lower().rstrip(".")
    if not host or host not in allowed:
        return False
    return True


class Handler(socketserver.BaseRequestHandler):
    def _deny(self, code: int, reason: str) -> None:
        body = f"{code} {reason}\n".encode()
        try:
            self.request.sendall(
                f"HTTP/1.1 {code} {reason}\r\nContent-Length: {len(body)}\r\n"
                "Connection: close\r\n\r\n".encode() + body
            )
        except OSError:
            pass
        self.server.log(f"DENY {self.client_address[0]} {reason}")

    def handle(self) -> None:
        self.request.settimeout(CONNECT_TIMEOUT)
        data = b""
        try:
            while b"\r\n\r\n" not in data and len(data) < MAX_HEADER:
                chunk = self.request.recv(4096)
                if not chunk:
                    return
                data += chunk
        except OSError:
            return
        if b"\r\n\r\n" not in data:
            self._deny(400, "bad-request")
            return
        head = data.split(b"\r\n\r\n", 1)[0].decode("latin-1", "replace")
        first = head.split("\r\n", 1)[0].split()
        if len(first) < 3 or first[0].upper() != "CONNECT":
            self._deny(405, "method-not-allowed")
            return
        host, _, port_text = first[1].rpartition(":")
        try:
            port = int(port_text)
        except ValueError:
            self._deny(400, "bad-port")
            return
        host = host.strip("[]").lower().rstrip(".")
        if port not in self.server.allowed_ports:
            self._deny(403, "port-denied")
            return
        if not host_allowed(host, self.server.allowed_hosts):
            self._deny(403, "host-denied")
            return
        try:
            upstream = socket.create_connection((host, port), timeout=CONNECT_TIMEOUT)
        except OSError as exc:
            self._deny(502, f"connect-failed:{type(exc).__name__}")
            return
        try:
            self.request.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            self.server.log(f"ALLOW {self.client_address[0]} {host}:{port}")
            self._relay(upstream)
        finally:
            upstream.close()

    def _relay(self, upstream: socket.socket) -> None:
        sockets = [self.request, upstream]
        for sock in sockets:
            sock.settimeout(RELAY_TIMEOUT)
        while True:
            readable, _, errored = select.select(sockets, [], sockets, RELAY_TIMEOUT)
            if errored or not readable:
                return
            for sock in readable:
                other = upstream if sock is self.request else self.request
                try:
                    chunk = sock.recv(65536)
                except OSError:
                    return
                if not chunk:
                    return
                try:
                    other.sendall(chunk)
                except OSError:
                    return


class ProxyServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address, allowed_hosts: set[str], allowed_ports=ALLOWED_PORTS):
        super().__init__(address, Handler)
        self.allowed_hosts = allowed_hosts
        self.allowed_ports = tuple(allowed_ports)

    def log(self, message: str) -> None:
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        print(f"{stamp} {message}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bind", default="10.200.0.1")
    parser.add_argument("--port", type=int, default=3128)
    parser.add_argument("--hosts-file", default="/etc/vulnlab/scope_hosts.txt")
    args = parser.parse_args()

    allowed = load_hosts(args.hosts_file)
    if not allowed:
        print(f"allowlist vazia ({args.hosts_file}); proxy não sobe", file=sys.stderr)
        return 1
    server = ProxyServer((args.bind, args.port), allowed)
    print(f"proxy em {args.bind}:{args.port}; {len(allowed)} hosts autorizados", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
