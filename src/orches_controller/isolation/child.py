"""Trusted fixed fixture, entered only by the synthetic isolation launcher."""
from __future__ import annotations

import ctypes
import errno
import json
import os
import resource
import signal
import socket
import sys
import time

libc = ctypes.CDLL(None, use_errno=True)


def syscall_ok(result: int) -> None:
    if result != 0:
        raise OSError(ctypes.get_errno(), "isolation setup failed")


def mount(source: str | None, target: str, kind: str | None, flags: int, data: str | None) -> None:
    def encoded(value: str | None) -> bytes | None:
        return value.encode() if value is not None else None
    syscall_ok(libc.mount(encoded(source), encoded(target), encoded(kind),
                          ctypes.c_ulong(flags), encoded(data)))


def drop_privileges() -> None:
    # Drop the bounding set while CAP_SETPCAP is still available.
    for capability in range(64):
        if libc.prctl(24, capability, 0, 0, 0) != 0 and ctypes.get_errno() != errno.EINVAL:
            raise OSError(ctypes.get_errno(), "capability drop failed")

    class Header(ctypes.Structure):
        _fields_ = [("version", ctypes.c_uint32), ("pid", ctypes.c_int)]

    class Data(ctypes.Structure):
        _fields_ = [("effective", ctypes.c_uint32), ("permitted", ctypes.c_uint32),
                    ("inheritable", ctypes.c_uint32)]

    header = Header(0x20080522, 0)
    data = (Data * 2)()
    syscall_ok(libc.capset(ctypes.byref(header), ctypes.byref(data)))
    syscall_ok(libc.prctl(38, 1, 0, 0, 0))  # PR_SET_NO_NEW_PRIVS
    if libc.prctl(39, 0, 0, 0, 0) != 1:
        raise RuntimeError("no_new_privs unavailable")


def main() -> int:
    config = json.loads(sys.stdin.read())
    separate = (os.readlink("/proc/self/ns/net") != config["host_net"]
                and os.readlink("/proc/self/ns/mnt") != config["host_mount"]
                and os.readlink("/proc/self/ns/user") != config["host_user"]
                and os.getpid() == 1)
    loopback_only = all(name == "lo" for _, name in socket.if_nameindex())
    if not separate or not loopback_only:
        raise RuntimeError("namespace setup failed")
    fd_closed = True
    for fd in (config["decoy_fd"], config["socket_fd"]):
        try:
            os.fstat(fd)
        except OSError as exc:
            fd_closed = fd_closed and exc.errno == errno.EBADF
        else:
            fd_closed = False
    if not fd_closed:
        raise RuntimeError("inherited descriptor")
    # New private mount tree: no host filesystem, only one approved bind mount.
    mount(None, "/", None, 16384 | 262144, None)  # MS_REC | MS_PRIVATE
    mount("tmpfs", config["root"], "tmpfs", 2 | 4 | 8, "size=16m,mode=0700")
    root = config["root"]
    for name in ("workspace", "tmp", "home"):
        os.mkdir(root + "/" + name, 0o700)
    mount("tmpfs", root + "/tmp", "tmpfs", 2 | 4 | 8, "size=8m,mode=0700")
    mount("tmpfs", root + "/home", "tmpfs", 2 | 4 | 8, "size=8m,mode=0700")
    mount(config["workspace"], root + "/workspace", None, 4096, None)  # MS_BIND
    mount(None, root + "/workspace", None, 4096 | 32 | 2 | 4 | 8, None)
    mount(None, root, None, 32 | 1 | 2 | 4 | 8, "size=16m,mode=0700")  # read-only root
    os.chroot(root)
    os.chdir("/")
    drop_privileges()
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (1048576, 1048576))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
    resource.setrlimit(resource.RLIMIT_CPU, (5, 5))
    resource.setrlimit(resource.RLIMIT_AS, (256 * 1024 * 1024, 256 * 1024 * 1024))
    os.environ.clear()
    os.environ.update({"HOME": "/home", "TMPDIR": "/tmp", "PATH": ""})
    # PID 1 reports the actual exit/signal of its direct fixed-fixture child.
    pid = os.fork()
    if pid:
        _, status = os.waitpid(pid, 0)
        if os.WIFSIGNALED(status):
            print('{"fixture":"signal"}', flush=True)
            return 73
        return os.WEXITSTATUS(status) if os.WIFEXITED(status) else 125
    try:
        code = run_fixture(config, separate, fd_closed, loopback_only)
    except Exception:  # noqa: BLE001 - never emit host paths or exception text
        print('{"setup":"failed"}', flush=True)
        code = 125
    os._exit(code)


def run_fixture(config: dict, separate: bool, fd_closed: bool, loopback_only: bool) -> int:
    if config["fixture"] == "timeout":
        time.sleep(30)
        return 1
    if config["fixture"] == "signal":
        os.kill(os.getpid(), signal.SIGKILL)
        return 125
    if config["fixture"] == "fail":
        print('{"fixture":"failed"}', flush=True)
        return 17
    with open("/workspace/input.txt", encoding="utf-8") as source:
        workspace_read = source.read() == "synthetic input\n"
    with open("/workspace/result.txt", "x", encoding="utf-8") as output:
        output.write("synthetic output\n")
    with open("/tmp/scratch", "x", encoding="utf-8") as output:
        output.write("temporary\n")
    try:
        with open(config["decoy"], encoding="utf-8"):
            pass
    except FileNotFoundError:
        decoy_hidden = True
    else:
        decoy_hidden = False
    os.symlink(config["decoy"], "/workspace/escape")
    try:
        with open("/workspace/escape", encoding="utf-8"):
            pass
    except FileNotFoundError:
        symlink_denied = True
    else:
        symlink_denied = False
    try:
        with open("/unapproved", "x", encoding="utf-8"):
            pass
    except OSError as exc:
        root_read_only = exc.errno in (errno.EROFS, errno.EACCES)
    else:
        root_read_only = False
    try:
        with open("/tmp/size-limit", "wb") as output:
            output.write(b"x" * 1048577)
    except OSError as exc:
        file_limit_enforced = exc.errno == errno.EFBIG
    else:
        file_limit_enforced = False
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
            client.settimeout(0.5)
            client.connect(("127.0.0.1", config["port"]))
    except OSError:
        listener_denied = True
    else:
        listener_denied = False
    print(json.dumps({
        "namespaces": separate, "fd_closed": fd_closed, "workspace_read": workspace_read,
        "workspace_write": True, "host_decoy_denied": decoy_hidden,
        "symlink_escape_denied": symlink_denied, "root_read_only": root_read_only,
        "loopback_only": loopback_only, "file_limit_enforced": file_limit_enforced,
        "host_listener_denied": listener_denied,
        "limits": (
            resource.getrlimit(resource.RLIMIT_FSIZE) == (1048576, 1048576)
            and resource.getrlimit(resource.RLIMIT_CORE) == (0, 0)
            and resource.getrlimit(resource.RLIMIT_NOFILE) == (64, 64)
            and resource.getrlimit(resource.RLIMIT_CPU) == (5, 5)
            and resource.getrlimit(resource.RLIMIT_AS) == (256 * 1024 * 1024, 256 * 1024 * 1024)
        ),
        "no_new_privs": libc.prctl(39, 0, 0, 0, 0) == 1,
    }, sort_keys=True), flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001 - do not reveal host paths or setup details
        print('{"setup":"failed"}', flush=True)
        sys.exit(125)
