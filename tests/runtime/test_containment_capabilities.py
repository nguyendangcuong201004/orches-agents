"""Synthetic metadata tests; no system resources or provider processes are started."""
import unittest
from unittest.mock import patch

from orches_controller.runtime import containment_capabilities as cap, worker_preflight

MOUNT = "29 20 0:26 / /sys/fs/cgroup/unified rw,nosuid - cgroup2 cgroup rw\n"
MEMBER = "2:cpu:/\n0::/tenant\n"


class ContainmentMetadataTests(unittest.TestCase):
    def test_mount_and_membership_parsing(self):
        self.assertEqual(cap.parse_cgroup2_mounts(MOUNT), [("/", "/sys/fs/cgroup/unified", False)])
        self.assertEqual(cap.parse_unified_membership(MEMBER), "/tenant")
        result = cap.assess_metadata(MOUNT, MEMBER, writable=True, controllers="cpu memory\n",
                                     kill_file=True, pidfd_api=True)
        self.assertEqual(result["_current_path"], "/sys/fs/cgroup/unified/tenant")
        self.assertEqual(result["controllers"], ["cpu", "memory"])
        self.assertEqual(result["delegation"], "unverified")
        self.assertEqual(result["process_container"], "unverified")
        self.assertEqual(result["pidfd_api"], "unverified")
        self.assertFalse(result["runtime_allowed"])

    def test_root_translation_and_escaped_mountpoint(self):
        mount = r"29 20 0:26 /tenant /sys/test\040cg rw - cgroup2 cgroup rw" + "\n"
        result = cap.assess_metadata(mount, MEMBER)
        self.assertEqual(result["_current_path"], "/sys/test cg")

    def test_missing_or_malformed_metadata_is_unverified(self):
        for mount, member in (("", MEMBER), ("broken", MEMBER), (MOUNT, "broken"),
                              (MOUNT, "0::/../outside\n")):
            with self.subTest(mount=mount, member=member):
                result = cap.assess_metadata(mount, member)
                self.assertEqual(result["process_container"], "unverified")
                self.assertEqual(result["delegation"], "unverified")

    def test_read_only_and_missing_delegation(self):
        readonly = MOUNT.replace("unified rw,", "unified ro,")
        result = cap.assess_metadata(readonly, MEMBER, writable=True)
        self.assertTrue(result["mount_read_only"])
        self.assertFalse(result["current_directory_writable"])
        self.assertEqual(result["delegation"], "requires_operator_setup")
        self.assertEqual(result["cgroup_kill_at_current_directory"], "unavailable")

    def test_multiple_mounts_are_not_guessed(self):
        result = cap.assess_metadata(MOUNT + MOUNT, MEMBER, writable=True, kill_file=True)
        self.assertNotIn("_current_path", result)
        self.assertEqual(result["delegation"], "unverified")

    def test_absent_runtime_and_pidfd(self):
        result = cap.assess_metadata(MOUNT, MEMBER)
        self.assertEqual(result["podman_executable"], "unavailable")
        self.assertEqual(result["docker_executable"], "unavailable")
        self.assertEqual(result["pidfd_api"], "unavailable")
        self.assertEqual(result["actual_model_calls"], 0)

    def test_daemon_socket_is_not_contacted(self):
        result = cap.assess_metadata(MOUNT, MEMBER, docker=True, docker_socket=True)
        self.assertTrue(result["docker_socket_present"])
        self.assertEqual(result["docker_daemon"], "unverified")
        self.assertEqual(result["process_container"], "unverified")

    def test_local_inspection_never_starts_process_or_connects(self):
        with patch("subprocess.Popen", side_effect=AssertionError("process execution")), \
             patch("socket.socket.connect", side_effect=AssertionError("socket connection")):
            result = cap.inspect_local_capabilities()
        self.assertFalse(result["runtime_allowed"])
        self.assertEqual(result["actual_model_calls"], 0)

    def test_readiness_fails_closed(self):
        fake = cap.assess_metadata(MOUNT, MEMBER)
        with patch.object(worker_preflight, "inspect_local_capabilities", return_value=fake):
            result = worker_preflight.worker_preflight()
        for name in ("process_container_availability", "cgroup_delegation",
                     "launcher_race_protection", "fresh_interpreter_startup",
                     "synthetic_descendant_termination", "process_group_escape_prevention",
                     "real_opencode_supervision"):
            self.assertEqual(result["checks"][name]["status"], "blocked", name)
        self.assertFalse(result["runtime_allowed"])
        self.assertEqual(result["actual_model_calls"], 0)


if __name__ == "__main__":
    unittest.main()
