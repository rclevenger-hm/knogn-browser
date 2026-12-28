"""Exercise the actual preflight CLI with synthetic Linux memory hierarchies."""
from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine/chromium"))
import preflight


class PreflightMemoryTests(unittest.TestCase):
    def run_preflight(self, hierarchy, host_gib=64, platform_name="linux"):
        stdout, stderr = io.StringIO(), io.StringIO()
        def read_text(path, *args, **kwargs):
            try:
                return hierarchy[path.as_posix()]
            except KeyError:
                raise FileNotFoundError(str(path)) from None

        with patch.object(sys, "argv", ["preflight.py", "--workspace", str(ROOT),
                    "--min-disk-gib", "0", "--skip-tools"]), \
                patch.object(sys, "platform", platform_name), \
                patch.object(preflight.platform, "machine", return_value="x86_64"), \
                patch.object(preflight, "total_memory_bytes", return_value=None if host_gib is None else host_gib * preflight.GIB), \
                patch.object(Path, "read_text", read_text), \
                redirect_stdout(stdout), redirect_stderr(stderr):
            status = preflight.main()
        return status, stdout.getvalue(), stderr.getvalue()

    def test_nested_parent_ceiling_rejects_even_when_child_unlimited(self):
        status, out, err = self.run_preflight({
            "/proc/self/cgroup": "0::/builder/session\n",
            "/sys/fs/cgroup/builder/session/memory.max": "max\n",
            "/sys/fs/cgroup/builder/memory.max": str(8 * preflight.GIB),
            "/sys/fs/cgroup/memory.max": "max",
        })
        self.assertEqual(status, 1)
        self.assertIn("memory_gib=8.0", out)
        self.assertIn("cgroup_memory_limit_gib=8.0", out)
        self.assertIn("minimum 16.0 GiB", err)

    def test_root_ceiling_is_honored(self):
        status, out, _ = self.run_preflight({
            "/proc/self/cgroup": "0::/\n",
            "/sys/fs/cgroup/memory.max": str(12 * preflight.GIB),
        })
        self.assertEqual(status, 1)
        self.assertIn("memory_gib=12.0", out)

    def test_lowest_finite_ceiling_and_physical_memory(self):
        hierarchy = {
            "/proc/self/cgroup": "0::/builder/session\n",
            "/sys/fs/cgroup/builder/session/memory.max": str(24 * preflight.GIB),
            "/sys/fs/cgroup/builder/memory.max": str(32 * preflight.GIB),
            "/sys/fs/cgroup/memory.max": "max",
        }
        status, out, _ = self.run_preflight(hierarchy)
        self.assertEqual(status, 0)
        self.assertIn("memory_gib=24.0", out)
        status, out, _ = self.run_preflight(hierarchy, host_gib=20)
        self.assertEqual(status, 0)
        self.assertIn("memory_gib=20.0", out)

    def test_unlimited_or_unavailable_hierarchy_preserves_host_result(self):
        for hierarchy in ({}, {"/proc/self/cgroup": "0::/", "/sys/fs/cgroup/memory.max": "max"}):
            status, out, _ = self.run_preflight(hierarchy, host_gib=32)
            self.assertEqual(status, 0)
            self.assertIn("memory_gib=32.0", out)
            self.assertNotIn("cgroup_memory_limit_gib=", out)

    def test_known_low_ceiling_rejects_when_physical_memory_unknown(self):
        status, out, err = self.run_preflight({
            "/proc/self/cgroup": "0::/",
            "/sys/fs/cgroup/memory.max": str(4 * preflight.GIB),
        }, host_gib=None)
        self.assertEqual(status, 1)
        self.assertIn("memory_gib=4.0", out)
        self.assertIn("minimum 16.0 GiB", err)

    def test_non_linux_preserves_platform_memory_check(self):
        status, out, _ = self.run_preflight({
            "/proc/self/cgroup": "0::/",
            "/sys/fs/cgroup/memory.max": str(4 * preflight.GIB),
        }, host_gib=32, platform_name="darwin")
        self.assertEqual(status, 0)
        self.assertIn("memory_gib=32.0", out)
        self.assertNotIn("cgroup_memory_limit_gib=", out)
