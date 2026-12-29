import io
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))

from hud_variant_probe import TARGET_ENTRY, transform
from input_probe import HUD_ENTRIES
from support import baseline_file


class HudVariantProbeTests(unittest.TestCase):
    def test_changes_only_hpui_and_preserves_all_lengths_offsets(self):
        game_root = ROOT.parents[2]
        archive = baseline_file(game_root, "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts.xdf").read_bytes()
        index = baseline_file(game_root, "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts.xdt").read_bytes()
        patched_archive, patched_index, detail = transform(archive, index, None, None)
        self.assertEqual([TARGET_ENTRY], detail["entries"])
        self.assertEqual(len(archive), len(patched_archive))
        self.assertEqual(len(index), len(patched_index))
        with zipfile.ZipFile(io.BytesIO(archive)) as before, zipfile.ZipFile(io.BytesIO(patched_archive)) as after:
            self.assertNotEqual(before.read(TARGET_ENTRY), after.read(TARGET_ENTRY))
            self.assertEqual(before.read(HUD_ENTRIES[1]), after.read(HUD_ENTRIES[1]))
            for item in before.infolist():
                self.assertEqual(item.header_offset, after.getinfo(item.filename).header_offset)


if __name__ == "__main__":
    unittest.main()
