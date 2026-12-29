import io
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))

from input_probe import HUD_ENTRIES
from support import baseline_file
from visual_input_probe import patch_script, transform


class VisualInputProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        game_root = ROOT.parents[2]
        cls.archive = baseline_file(game_root, "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts.xdf").read_bytes()
        cls.index = baseline_file(game_root, "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts.xdt").read_bytes()

    def test_routes_callback_to_unconditionally_visible_fuse_animation(self):
        with zipfile.ZipFile(io.BytesIO(self.archive)) as package:
            for entry in HUD_ENTRIES:
                original = package.read(entry)
                patched, state = patch_script(original)
                self.assertEqual("patched", state)
                self.assertEqual(len(original), len(patched))
                self.assertEqual(original.count(b"shapeShifting") - 1, patched.count(b"shapeShifting"))
                self.assertEqual(original.count(b"initFuseState") + 1, patched.count(b"initFuseState"))
                self.assertEqual(original.count(b"canSwitch") - 1, patched.count(b"canSwitch"))
                self.assertEqual(original.count(b"transform") + 1, patched.count(b"transform"))
                self.assertEqual(original.count(b"VX_Node_HUD_HP_PC_PetToPeople") - 1,
                                 patched.count(b"VX_Node_HUD_HP_PC_PetToPeople"))
                self.assertEqual(original.count(b"VX_Node_HUD_HP_PC_PeopleToPet") + 1,
                                 patched.count(b"VX_Node_HUD_HP_PC_PeopleToPet"))
                self.assertEqual((patched, "equal"), patch_script(patched))

    def test_transform_preserves_every_container_length(self):
        patched_archive, patched_index, detail = transform(self.archive, self.index, None, None)
        self.assertEqual("visual-input-probe", detail["mode"])
        self.assertEqual(len(self.archive), len(patched_archive))
        self.assertEqual(len(self.index), len(patched_index))


if __name__ == "__main__":
    unittest.main()
