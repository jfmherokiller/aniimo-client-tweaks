import io
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))

from bytecode_edit import Chunk
from effect_input_probe import EFFECT_METHOD, RENAMED_SHAPE, patch_script, transform
from input_probe import HUD_ENTRIES, _callback
from support import baseline_file


class EffectInputProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        game_root = ROOT.parents[2]
        cls.archive = baseline_file(game_root, "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts.xdf").read_bytes()
        cls.index = baseline_file(game_root, "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts.xdt").read_bytes()

    def test_routes_callback_to_existing_switch_effect_at_exact_size(self):
        with zipfile.ZipFile(io.BytesIO(self.archive)) as package:
            for entry in HUD_ENTRIES:
                original = package.read(entry)
                patched, state = patch_script(original)
                self.assertEqual("patched", state)
                self.assertEqual(len(original), len(patched))
                chunk = Chunk(patched)
                _callback(chunk, EFFECT_METHOD)
                chunk.named(RENAMED_SHAPE)
                with self.assertRaises(ValueError):
                    chunk.named("shapeShifting")
                self.assertEqual((patched, "equal"), patch_script(patched))

    def test_transform_preserves_archive_index_and_offsets(self):
        patched_archive, patched_index, detail = transform(self.archive, self.index, None, None)
        self.assertEqual("effect-input-probe", detail["mode"])
        self.assertEqual(len(self.archive), len(patched_archive))
        self.assertEqual(len(self.index), len(patched_index))
        with zipfile.ZipFile(io.BytesIO(self.archive)) as before, zipfile.ZipFile(io.BytesIO(patched_archive)) as after:
            for entry in before.infolist():
                updated = after.getinfo(entry.filename)
                self.assertEqual(entry.header_offset, updated.header_offset)
                if entry.filename not in HUD_ENTRIES:
                    self.assertEqual(before.read(entry.filename), after.read(entry.filename))


if __name__ == "__main__":
    unittest.main()
