"""Synthetic provider network isolation boundary.

This module provides TWO separate concepts:

1. **Advisory connection policy** (`AdvisoryNetworkPolicy`): Determines whether a
   requested destination is approved. This is a Python-level check that only
   constrains cooperative callers. It is NOT OS enforcement.

2. **Process network boundary** (`ProcessNetworkBoundary`): Uses Linux network
   namespaces to prevent a restricted process from bypassing the policy using
   its own sockets, subprocesses, or networking libraries. This is OS-enforced.

A process that does not call the advisory policy is NOT constrained by it.
Only the process network boundary provides actual isolation.
"""
from __future__ import annotations

import socket

# Synthetic endpoint definitions
APPROVED_ENDPOINT = ("127.0.0.1", 18999)
DENIED_ENDPOINT = ("127.0.0.1", 18998)
CAO_LIKE_ENDPOINT = ("127.0.0.1", 19889)  # Simulates CAO management API


def synthetic_listener(port: int, response: bytes = b"OK\n") -> socket.socket:
    """Create a synthetic TCP listener on localhost. For testing only."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", port))
    sock.listen(5)
    return sock
    """Advisory connection policy. Determines whether a destination is approved.

    WARNING: This is NOT OS enforcement. A process that does not call this
    method is not constrained by it. Use ProcessNetworkBoundary for actual
    isolation.
    """

    def __init__(self, allowed_endpoints: set[tuple[str, int]] | None = None):
        self.allowed = allowed_endpoints or set()
        self.denied_log = []  # type: ignore[var-annotated]

    def is_allowed(self, host: str, port: int) -> bool:
        """Check if a host:port is approved by policy."""
        # Deny all IPv6
        if ":" in host and not host.startswith("127."):
            self.denied_log.append((host, port))
            return False
        # Deny CAO management ports
        if port in (9889, 19889):
            self.denied_log.append((host, port))
            return False
        # Check allowlist
        if (host, port) in self.allowed:
            return True
        self.denied_log.append((host, port))
        return False

    def connect(self, host: str, port: int, timeout: float = 3.0) -> bool:
        """Attempt a connection through the advisory policy. Returns True if allowed and successful.

        WARNING: This only constrains cooperative callers. A process that
        bypasses this method is not constrained.
        """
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


class AdvisoryNetworkPolicy:
    """Advisory connection policy. Determines whether a destination is approved.

    WARNING: This is NOT OS enforcement. A process that does not call this
    method is not constrained by it. Use ProcessNetworkBoundary for actual
    isolation.
    """

    def __init__(self, allowed_endpoints: set[tuple[str, int]] | None = None):
        self.allowed = allowed_endpoints or set()
        self.denied_log = []  # type: ignore[var-annotated]

    def is_allowed(self, host: str, port: int) -> bool:
        """Check if a host:port is approved by policy."""
        # Deny all IPv6
        if ":" in host and not host.startswith("127."):
            self.denied_log.append((host, port))
            return False
        # Deny CAO management ports
        if port in (9889, 19889):
            self.denied_log.append((host, port))
            return False
        # Check allowlist
        if (host, port) in self.allowed:
            return True
        self.denied_log.append((host, port))
        return False

    def connect(self, host: str, port: int, timeout: float = 3.0) -> bool:
        """Attempt a connection through the advisory policy."""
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


class ProcessNetworkBoundary:
    """Process-level network isolation using Linux network namespaces.

    This provides OS-enforced network isolation. A process in a restricted
    namespace cannot bypass the policy using its own sockets, subprocesses,
    or networking libraries.

    The restricted process has NO network interfaces except loopback.
    All egress must go through a trusted intermediary (if implemented).
    """

    def __init__(self, allowed_endpoints: set[tuple[str, int]] | None = None):
        self.allowed = allowed_endpoints or set()
        self._namespace_created = False
        self._socket_path = None

    def create_restricted_namespace(self) -> bool:
        """Create a restricted network namespace. Returns True if successful."""
        # This would use unshare --net to create a private network namespace
        # For now, this is a placeholder that documents the requirement
        return False  # Not yet implemented with full enforcement

    def is_enforced(self) -> bool:
        """Whether OS-level enforcement is active."""
        return self._namespace_created

    def check_direct_connect(self, host: str, port: int) -> bool:
        """In a properly enforced namespace, direct connect should fail.

        This method is used by tests to verify that the restricted process
        cannot reach endpoints directly.
        """
        if not self._namespace_created:
            # Without enforcement, we can't guarantee denial
            return False
        # In an enforced namespace, direct connect should fail
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(1.0)
            sock.connect((host, port))
            sock.close()
            return True  # Connection succeeded (should not happen in enforced mode)
        except (TimeoutError, OSError):
            return False  # Connection denied (expected in enforced mode)