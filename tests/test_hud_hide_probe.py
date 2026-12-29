import io
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))

from bytecode_edit import Chunk
from hud_hide_probe import HIDDEN_SHAPE, SHORT_EFFECT, TARGET_ENTRY, transform
from input_probe import HUD_ENTRIES
from support import baseline_file


class HudHideProbeTests(unittest.TestCase):
    def test_hpui_callback_hides_widget_at_exact_total_size(self):
        game_root = ROOT.parents[2]
        archive = baseline_file(game_root, "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts.xdf").read_bytes()
        index = baseline_file(game_root, "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts.xdt").read_bytes()
        patched_archive, patched_index, detail = transform(
            archive, index,
            game_root / "modding/tools/Aniimor/client",
            game_root / "Aniimo_Data/Plugins/x86_64/xlua.dll",
        )
        self.assertEqual([TARGET_ENTRY], detail["entries"])
        self.assertEqual(len(archive), len(patched_archive))
        self.assertEqual(len(index), len(patched_index))
        with zipfile.ZipFile(io.BytesIO(archive)) as before, zipfile.ZipFile(io.BytesIO(patched_archive)) as after:
            original = before.read(TARGET_ENTRY)
            patched = after.read(TARGET_ENTRY)
            self.assertEqual(len(original), len(patched))
            chunk = Chunk(patched)
            chunk.named(HIDDEN_SHAPE)
            chunk.named(SHORT_EFFECT)
            binding = chunk.named("setKeyBinding")[2]
            callbacks = [chunk.functions[key[1]] for key in binding.keys
                         if isinstance(key, tuple) and key[0] == "child"
                         and "uWidget" in chunk.functions[key[1]].keys
                         and "SetActive" in chunk.functions[key[1]].keys]
            self.assertEqual(1, len(callbacks))
            self.assertEqual(before.read(HUD_ENTRIES[1]), after.read(HUD_ENTRIES[1]))
            for item in before.infolist():
                self.assertEqual(item.header_offset, after.getinfo(item.filename).header_offset)


if __name__ == "__main__":
    unittest.main()
