import io
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))

from ark_virtual_proxy_probe import ENTRY, transform
from bytecode_edit import Chunk
from support import baseline_file


class ArkVirtualProxyProbeTests(unittest.TestCase):
    def test_virtual_proxy_is_local_reversible_and_exact_size(self):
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
            click = chunk.named("onClickPhotoBtn")[2]
            toggle = chunk.named("openPhotoPanel")[2]
            update = chunk.named("refreshPhotoBtnState")[2]
            destroy = chunk.named("onDestroy")[2]
            self.assertIn("Hud/SwitchPet", binding.keys)
            joined = "\n".join(map(str, click.keys + toggle.keys + update.keys + destroy.keys))
            for required in ("createPetVirtualEntityWithPetId", "safeDestroy", "setModelVisible",
                             "setCurPetVisible", "SetTransformPosition", "GetPositionAgentPosEx",
                             "SetTransformRotation", "GetPositionAgentRotationEx", "isMoving",
                             "playAnimation", "RunLoop", "Idle", "Common.Const.PlayableConst",
                             "addRepeatTimer", "removeTimer", "onDestroy"):
                self.assertIn(required, joined)
            self.assertNotIn("transform", update.keys)
            self.assertIn("Core.Common.CallbackHandler", click.keys)
            self.assertNotIn("CallbackHandler", click.keys)
            self.assertNotIn("PlayableConst", update.keys)
            for forbidden in ("RPC_", "serverMsg", "sendSwitchControlRequest", "switchToPet",
                              "switchControl", "controlEntity", "followEntity", "refreshFollowState"):
                self.assertNotIn(forbidden, joined)
            self.assertEqual(64, len(chunk.functions))
            for item in before.infolist():
                self.assertEqual(item.header_offset, after.getinfo(item.filename).header_offset)


if __name__ == "__main__":
    unittest.main()
