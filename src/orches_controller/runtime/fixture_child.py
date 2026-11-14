"""Fixed stand-in for lifecycle tests; never imports or starts CAO."""
from __future__ import annotations

import json
import os
import signal
import socket
import sys
import time


def main() -> int:
    config = json.loads(sys.stdin.readline())
    if config["mode"] == "startup_fail":
        return 23
    if config["mode"] == "timeout":
        time.sleep(30)
        return 1
    running = True

    def stop(_signum: int, _frame: object) -> None:
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    path = config["socket"]
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(path)
        server.listen(1)
        server.settimeout(0.2)
        print(json.dumps({"ready": True, "pid": os.getpid(), "pgid": os.getpgrp(),
                          "env_matches": dict(os.environ) == config["environment"]}), flush=True)
        while running:
            try:
                connection, _ = server.accept()
            except TimeoutError:
                continue
            with connection:
                request = connection.recv(64)
                if request == b"fixture-health":
                    connection.sendall(b"fixture-ok" if config["mode"] != "health_fail" else b"fixture-fail")
    if config["mode"] != "cleanup_fail":
        os.unlink(path)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001 - never emit arbitrary path or error content
        sys.exit(125)
