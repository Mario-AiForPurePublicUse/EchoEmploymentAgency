"""The Face Engine's browser code, run under Node with a fake clock and fake providers: the manager's lifecycle and resource limits, the state rules, the speech tracker, the Echo adapter, the
companion page's decisions, and the check on what the renderer is given. Skipped where Node is not installed; the browser code itself needs no Node to run."""
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "Node is not installed")
class FaceEngineBrowserCode(unittest.TestCase):
    def test_the_node_tests_pass(self):
        run = subprocess.run([NODE, "--test", str(ROOT / "face-engine" / "tests" / "node")], capture_output=True, text=True, timeout=180, cwd=ROOT)
        self.assertEqual(run.returncode, 0, run.stdout[-3000:] + run.stderr[-1500:])         # Node exits non-zero when any test fails

    def test_the_vendored_renderer_matches_its_pin(self):
        run = subprocess.run([NODE, str(ROOT / "face-engine" / "scripts" / "verify-vendor.mjs")], capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == "__main__":
    unittest.main()
