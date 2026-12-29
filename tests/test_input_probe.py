import io
import json
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))

from archive_patch import read_json
from input_probe import HUD_ENTRIES, PROBE_METHOD, patch_script, transform
from support import baseline_file


class InputProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        game_root = ROOT.parents[2]
        cls.archive = baseline_file(game_root, "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts.xdf").read_bytes()
        cls.index = baseline_file(game_root, "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts.xdt").read_bytes()

    def test_replaces_only_callback_method_with_equal_length_probe(self):
        with zipfile.ZipFile(io.BytesIO(self.archive)) as package:
            for entry in HUD_ENTRIES:
                original = package.read(entry)
                patched, state = patch_script(original)
                self.assertEqual("patched", state)
                self.assertEqual(len(original), len(patched))
                self.assertIn(PROBE_METHOD.encode(), patched)
                self.assertEqual(1, patched.count(PROBE_METHOD.encode()))
                self.assertGreaterEqual(patched.count(b"shapeShifting"), 1)
                self.assertEqual((patched, "equal"), patch_script(patched))

    def test_transform_preserves_archive_and_index_lengths_and_other_payloads(self):
        patched_archive, patched_index, detail = transform(self.archive, self.index, None, None)
        self.assertEqual("input-probe", detail["mode"])
        self.assertEqual(len(self.archive), len(patched_archive))
        self.assertEqual(len(self.index), len(patched_index))

        before_meta = read_json(self.index)
        after_meta = read_json(patched_index)
        before_rows = {row["CEName"]: row for row in before_meta["CMList"]}
        after_rows = {row["CEName"]: row for row in after_meta["CMList"]}
        with zipfile.ZipFile(io.BytesIO(self.archive)) as before_zip, zipfile.ZipFile(io.BytesIO(patched_archive)) as after_zip:
            for info in before_zip.infolist():
                self.assertEqual(info.header_offset, after_zip.getinfo(info.filename).header_offset)
                if info.filename not in HUD_ENTRIES:
                    self.assertEqual(before_zip.read(info.filename), after_zip.read(info.filename))
                self.assertEqual(before_rows[info.filename]["CEOffset"], after_rows[info.filename]["CEOffset"])


if __name__ == "__main__":
    unittest.main()
