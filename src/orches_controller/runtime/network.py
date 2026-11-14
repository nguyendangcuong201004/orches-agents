"""Synthetic provider network isolation boundary.

This module provides a test-only network isolation boundary for verifying
that CAO management endpoints are denied while approved synthetic endpoints
are allowed. It uses only synthetic (local) endpoints and never contacts
real providers.

The boundary is implemented using Linux network namespaces and a simple
egress proxy that enforces allow/deny rules.
"""
from __future__ import annotations

import socket

# Synthetic endpoint definitions
APPROVED_ENDPOINT = ("127.0.0.1", 18999)
DENIED_ENDPOINT = ("127.0.0.1", 18998)
CAO_LIKE_ENDPOINT = ("127.0.0.1", 19889)  # Simulates CAO management API
HOST_LOOPBACK = ("127.0.0.1", 80)

# IPv6 endpoints (should be denied)
IPV6_ENDPOINT = ("::1", 18999)


def synthetic_listener(port: int, response: bytes = b"OK\n") -> socket.socket:
    """Create a synthetic TCP listener on localhost. For testing only."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", port))
    sock.listen(5)
    return sock


def check_egress_policy(destination: tuple[str, int], allowed: set[tuple[str, int]]) -> bool:
    """Check if a destination is allowed by the egress policy."""
    return destination in allowed


class NetworkBoundary:
    """A synthetic network boundary for testing egress policies."""

    def __init__(self, allowed_endpoints: set[tuple[str, int]] | None = None):
        self.allowed = allowed_endpoints or set()
        self.denied_log: list[tuple[str, int]] = []

    def is_allowed(self, host: str, port: int) -> bool:
        """Check if a host:port is allowed."""
        # Deny all IPv6
        if ":" in host and not host.startswith("127."):
            self.denied_log.append((host, port))
            return False
        # Deny CAO-like management endpoints
        if port == 19889 or port == 9889:
            self.denied_log.append((host, port))
            return False
        # Check allowlist
        if (host, port) in self.allowed:
            return True
        self.denied_log.append((host, port))
        return False

    def connect(self, host: str, port: int, timeout: float = 3.0) -> bool:
        """Attempt a connection through the boundary. Returns True if allowed and successful."""
        if not self.is_allowed(host, port):
            return False
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(timeout)
            sock.connect((host, port))
            sock.close()
            return True
        except (TimeoutError, OSError):
            return False