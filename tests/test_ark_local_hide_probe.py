import io
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))

from ark_local_hide_probe import ENTRY, transform
from bytecode_edit import Chunk
from support import baseline_file


class ArkLocalHideProbeTests(unittest.TestCase):
    def test_fallback_switch_binding_hides_player_without_rpc(self):
        game_root = ROOT.parents[2]
        archive = baseline_file(game_root, "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts.xdf").read_bytes()
        index = baseline_file(game_root, "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts.xdt").read_bytes()
        patched_archive, patched_index, detail = transform(archive, index, None, None)
        self.assertEqual([ENTRY], detail["entries"])
        self.assertEqual(len(archive), len(patched_archive))
        self.assertEqual(len(index), len(patched_index))
        with zipfile.ZipFile(io.BytesIO(archive)) as before, zipfile.ZipFile(io.BytesIO(patched_archive)) as after:
            original, patched = before.read(ENTRY), after.read(ENTRY)
            self.assertEqual(len(original), len(patched))
            chunk = Chunk(patched)
            binding = chunk.named("bindBtnPhotoEvents")[2]
            self.assertIn("Hud/SwitchPet", binding.keys)
            action = chunk.named("onClickPhotoBtn")[2]
            self.assertIn("me", action.keys)
            self.assertIn("setModelVisible", action.keys)
            self.assertNotIn("RPC_CS_StartControll", action.keys)
            self.assertNotIn("requestSwitchToPet", action.keys)
            for item in before.infolist():
                self.assertEqual(item.header_offset, after.getinfo(item.filename).header_offset)


if __name__ == "__main__":
    unittest.main()
