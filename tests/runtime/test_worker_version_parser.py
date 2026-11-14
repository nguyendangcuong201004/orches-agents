import unittest

from orches_controller.runtime.worker_preflight import parse_opencode_version


class VersionParserTests(unittest.TestCase):
    def test_supported(self):
        for value in ("2.3.0", "opencode v2.3.0\n"):
            self.assertEqual(parse_opencode_version(value), "2.3.0")

    def test_invalid(self):
        for value in ("", "output 2.3.0", "2.3.0 extra", "02.3.0", "2.3", "v2.3.0"):
            self.assertIsNone(parse_opencode_version(value))

    def test_mismatch_is_not_pinned(self):
        self.assertNotEqual(parse_opencode_version("2.3.1"), "2.3.0")
