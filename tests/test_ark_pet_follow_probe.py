import io
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))

from ark_pet_follow_probe import ENTRY, transform
from bytecode_edit import Chunk
from support import baseline_file


class ArkPetFollowProbeTests(unittest.TestCase):
    def test_fallback_toggles_local_pet_follow_without_control_calls(self):
        game_root = ROOT.parents[2]
        archive = baseline_file(game_root, "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts.xdf").read_bytes()
        index = baseline_file(game_root, "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts.xdt").read_bytes()
        patched_archive, patched_index, detail = transform(
            archive, index,
            game_root / "modding/tools/Aniimor/client",
            game_root / "Aniimo_Data/Plugins/x86_64/xlua.dll",
        )
        self.assertEqual([ENTRY], detail["entries"])
        self.assertEqual(len(archive), len(patched_archive))
        self.assertEqual(len(index), len(patched_index))
        with zipfile.ZipFile(io.BytesIO(archive)) as before, zipfile.ZipFile(io.BytesIO(patched_archive)) as after:
            original, patched = before.read(ENTRY), after.read(ENTRY)
            self.assertEqual(len(original), len(patched))
            chunk = Chunk(patched)
            binding = chunk.named("bindBtnPhotoEvents")[2]
            action = chunk.named("onClickPhotoBtn")[2]
            self.assertIn("Hud/SwitchPet", binding.keys)
            for key in ("getCurPetEntity", "_lt", "setModelVisible", "refreshFollowState",
                        "eModel", "followEntity", "enableFollow", "checkFollowVisible"):
                self.assertIn(key, action.keys)
            forbidden = ("RPC_", "serverMsg", "sendSwitchControlRequest", "switchToPet",
                         "switchControl", "controlEntity")
            for key in action.keys:
                self.assertFalse(any(token in str(key) for token in forbidden), key)
            for item in before.infolist():
                self.assertEqual(item.header_offset, after.getinfo(item.filename).header_offset)


if __name__ == "__main__":
    unittest.main()
