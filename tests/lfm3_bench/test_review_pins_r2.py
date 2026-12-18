"""Review round 2 pins (plan-owned: do not edit). Each test names the finding id it pins."""
import os
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))


class PinsR2(unittest.TestCase):
    def test_no_tracked_bytecode(self):
        """tracked-pyc: no __pycache__ / .pyc files may be committed, and __pycache__/ must be gitignored."""
        r = subprocess.run(["git", "-C", REPO, "ls-files", "--", "*.pyc", "*__pycache__*"],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "", "tracked bytecode:\n" + r.stdout)
        probe = os.path.join("scripts", "lfm3bench", "__pycache__", "x.cpython-314.pyc")
        r = subprocess.run(["git", "-C", REPO, "check-ignore", "-q", "--no-index", probe],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, "__pycache__/ is not gitignored")


if __name__ == "__main__":
    unittest.main()
