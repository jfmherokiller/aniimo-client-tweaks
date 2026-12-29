import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))

from source_patch import ENTRIES
from support import copy_baseline_game


class CliTests(unittest.TestCase):
    def test_check_outputs_json(self):
        game_root = ROOT.parents[2]
        with tempfile.TemporaryDirectory() as temporary:
            test_game = copy_baseline_game(game_root, Path(temporary) / "Aniimo", ENTRIES)
            result = subprocess.run(
                [sys.executable, str(ROOT / "app/main.py"), "check", "--game-dir", str(test_game), "--json"],
                text=True,
                capture_output=True,
                check=False,
            )

        self.assertEqual(0, result.returncode, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual("0.2.5-diagnostic", report["version"])
        self.assertIn(report["state"], {"compatible", "already_equal", "installed"})


if __name__ == "__main__":
    unittest.main()
