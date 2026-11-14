"""Fixed synthetic Reviewer fixture; never runs Codex or untrusted programs."""
from __future__ import annotations

import errno
import hashlib
import importlib.util
import json
import os
import resource
import signal
import socket
import stat
import sys
import time
from pathlib import Path

# Load only the Worker's fixed mount/capability primitives before entering chroot.
source = Path(__file__).resolve().parents[1] / "isolation" / "child.py"
module_spec = importlib.util.spec_from_file_location("synthetic_isolation_primitives", source)
if module_spec is None or module_spec.loader is None:
    raise RuntimeError("isolation primitives unavailable")
primitives = importlib.util.module_from_spec(module_spec)
module_spec.loader.exec_module(primitives)


def denied(operation: object, *, allow_eacces: bool = False) -> bool:
    try:
        operation()  # type: ignore[operator]
    except OSError as exc:
        return exc.errno == errno.EROFS or (allow_eacces and exc.errno == errno.EACCES)
    return False


def fixture(config: dict) -> int:
    if config["fixture"] == "timeout":
        time.sleep(30)
        return 1
    if config["fixture"] == "signal":
        os.kill(os.getpid(), signal.SIGKILL)
        return 125
    if config["fixture"] == "fail":
        print('{"fixture":"failed"}', flush=True)
        return 17
    actual = {}
    for name in sorted(config["hashes"]):
        with open("/snapshot/" + name, "rb") as source_file:
            actual[name] = hashlib.sha256(source_file.read()).hexdigest()
    snapshot_matches = actual == config["hashes"] and sorted(os.listdir("/snapshot")) == sorted(actual)
    write_denied = denied(lambda: open("/snapshot/normalizer.py", "a").close(), allow_eacces=True)
    create_denied = denied(lambda: open("/snapshot/new", "x").close())
    delete_denied = denied(lambda: os.unlink("/snapshot/normalizer.py"))
    rename_denied = denied(lambda: os.rename("/snapshot/normalizer.py", "/snapshot/renamed"))
    with open("/tmp/scratch", "x", encoding="utf-8") as scratch:
        scratch.write("synthetic scratch")
    try:
        with open(config["decoy"], encoding="utf-8"):
            pass
    except FileNotFoundError:
        direct_host_denied = True
    else:
        direct_host_denied = False
    os.symlink(config["decoy"], "/tmp/escape")
    try:
        with open("/tmp/escape", encoding="utf-8"):
            pass
    except FileNotFoundError:
        outside_denied = True
    else:
        outside_denied = False
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
            client.settimeout(0.5)
            client.connect(("127.0.0.1", config["port"]))
    except OSError:
        listener_denied = True
    else:
        listener_denied = False
    expected_env = {
        "HOME": "/environment/home", "CODEX_HOME": "/environment/codex",
        "XDG_CONFIG_HOME": "/environment/xdg-config",
        "XDG_DATA_HOME": "/environment/xdg-data", "XDG_CACHE_HOME": "/environment/xdg-cache",
        "TMPDIR": "/tmp", "PATH": "",
    }
    with open("/environment/codex/config.toml", "rb") as base_file:
        base_empty = base_file.read() == b""
    with open("/environment/codex/orches_reviewer.config.toml", "rb") as profile_file:
        layer_matches = hashlib.sha256(profile_file.read()).hexdigest() == config["layer_hash"]
    empty_dirs = all(not os.listdir("/environment/" + name)
                     for name in ("home", "xdg-config", "xdg-data", "xdg-cache"))
    print(json.dumps({
        "snapshot_matches": snapshot_matches, "write_denied": write_denied,
        "create_denied": create_denied, "delete_denied": delete_denied,
        "rename_denied": rename_denied, "outside_denied": outside_denied,
        "direct_host_denied": direct_host_denied,
        "host_listener_denied": listener_denied, "environment_exact": dict(os.environ) == expected_env,
        "codex_inventory_exact": sorted(os.listdir("/environment/codex"))
        == ["config.toml", "orches_reviewer.config.toml"] and base_empty and layer_matches and empty_dirs,
        "namespaces": True, "fd_closed": True,
    }, sort_keys=True), flush=True)
    return 0


def main() -> int:
    config = json.loads(sys.stdin.read())
    if (os.getpid() != 1 or os.readlink("/proc/self/ns/net") == config["host_net"]
            or os.readlink("/proc/self/ns/mnt") == config["host_mount"]
            or os.readlink("/proc/self/ns/user") == config["host_user"]
            or any(name != "lo" for _, name in socket.if_nameindex())):
        raise RuntimeError("namespace mismatch")
    for fd in (config["decoy_fd"], config["socket_fd"]):
        try:
            os.fstat(fd)
        except OSError as exc:
            if exc.errno != errno.EBADF:
                raise
        else:
            raise RuntimeError("inherited descriptor")
    mount = primitives.mount
    root = config["root"]
    mount(None, "/", None, 16384 | 262144, None)
    mount("tmpfs", root, "tmpfs", 2 | 4 | 8, "size=16m,mode=0700")
    for name in ("snapshot", "environment", "tmp"):
        os.mkdir(root + "/" + name, 0o700)
    mount("tmpfs", root + "/tmp", "tmpfs", 2 | 4 | 8, "size=8m,mode=0700")
    # Copy verified bytes into a namespace-private tmpfs; do not bind the
    # same-user-writable host snapshot into the Reviewer.
    mount("tmpfs", root + "/snapshot", "tmpfs", 2 | 4 | 8, "size=8m,mode=0700")
    for name, expected in sorted(config["hashes"].items()):
        fd = os.open(config["snapshot"] + "/" + name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as source_file:
            info = os.fstat(source_file.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 65536:
                raise RuntimeError("unsafe snapshot file")
            content = source_file.read(65537)
        if hashlib.sha256(content).hexdigest() != expected:
            raise RuntimeError("snapshot digest mismatch")
        with open(root + "/snapshot/" + name, "xb") as target:
            target.write(content)
        os.chmod(root + "/snapshot/" + name, 0o400)
    mount(None, root + "/snapshot", None, 32 | 1 | 2 | 4 | 8, "size=8m,mode=0700")
    mount(config["environment"], root + "/environment", None, 4096, None)
    mount(None, root + "/environment", None, 4096 | 32 | 1 | 2 | 4 | 8, None)
    mount(None, root, None, 32 | 1 | 2 | 4 | 8, "size=16m,mode=0700")
    os.chroot(root)
    os.chdir("/snapshot")
    primitives.drop_privileges()
    for limit, value in ((resource.RLIMIT_CORE, 0), (resource.RLIMIT_FSIZE, 1048576),
                         (resource.RLIMIT_NOFILE, 64), (resource.RLIMIT_CPU, 5),
                         (resource.RLIMIT_AS, 256 * 1024 * 1024)):
        resource.setrlimit(limit, (value, value))
    os.environ.clear()
    os.environ.update({
        "HOME": "/environment/home", "CODEX_HOME": "/environment/codex",
        "XDG_CONFIG_HOME": "/environment/xdg-config", "XDG_DATA_HOME": "/environment/xdg-data",
        "XDG_CACHE_HOME": "/environment/xdg-cache", "TMPDIR": "/tmp", "PATH": "",
    })
    pid = os.fork()
    if pid:
        _, status = os.waitpid(pid, 0)
        if os.WIFSIGNALED(status):
            print('{"fixture":"signal"}', flush=True)
            return 73
        return os.WEXITSTATUS(status) if os.WIFEXITED(status) else 125
    try:
        code = fixture(config)
    except Exception:  # noqa: BLE001 - no fixture paths or exception text in reports
        print('{"setup":"failed"}', flush=True)
        code = 125
    os._exit(code)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001 - no sensitive setup details
        print('{"setup":"failed"}', flush=True)
        sys.exit(125)
