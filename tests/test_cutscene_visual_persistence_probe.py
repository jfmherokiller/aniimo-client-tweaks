import io
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))

from bytecode_edit import Chunk
from cutscene_visual_persistence_probe import BASE_ENTRY, PETS_ENTRY, transform
from support import baseline_file


class CutsceneVisualPersistenceProbeTests(unittest.TestCase):
    def test_cutscene_untwine_keeps_only_a_local_visual_proxy(self):
        game_root = ROOT.parents[2]
        archive = baseline_file(game_root, "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts.xdf").read_bytes()
        index = baseline_file(game_root, "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts.xdt").read_bytes()
        patched_archive, patched_index, detail = transform(
            archive, index,
            game_root / "modding/tools/Aniimor/client",
            game_root / "Aniimo_Data/Plugins/x86_64/xlua.dll",
        )
        self.assertEqual([BASE_ENTRY, PETS_ENTRY], detail["entries"])
        self.assertEqual(len(archive), len(patched_archive))
        self.assertEqual(len(index), len(patched_index))
        equal_archive, equal_index, equal_detail = transform(
            patched_archive, patched_index,
            game_root / "modding/tools/Aniimor/client",
            game_root / "Aniimo_Data/Plugins/x86_64/xlua.dll",
        )
        self.assertEqual("equal", equal_detail["state"])
        self.assertEqual(patched_archive, equal_archive)
        self.assertEqual(patched_index, equal_index)

        with zipfile.ZipFile(io.BytesIO(archive)) as before, zipfile.ZipFile(io.BytesIO(patched_archive)) as after:
            for entry in (BASE_ENTRY, PETS_ENTRY):
                self.assertEqual(len(before.read(entry)), len(after.read(entry)))
                self.assertEqual(before.getinfo(entry).header_offset, after.getinfo(entry).header_offset)

            old_base = Chunk(before.read(BASE_ENTRY))
            new_base = Chunk(after.read(BASE_ENTRY))
            old_pets = Chunk(before.read(PETS_ENTRY))
            new_pets = Chunk(after.read(PETS_ENTRY))

            binding = new_base.named("bindBtnPhotoEvents")[2]
            click = new_base.named("onClickPhotoBtn")[2]
            toggle = new_base.named("openPhotoPanel")[2]
            destroy = new_base.named("onDestroy")[2]
            self.assertIn("Hud/SwitchPet", binding.keys)
            self.assertNotIn("Hud/QuickPhoto", binding.keys)
            self.assertIn("Hud/Snapshot", binding.keys)
            self.assertNotIn("Hud/Snapshott", binding.keys)
            binding_children = [
                new_base.functions[key[1]] for key in binding.keys
                if isinstance(key, tuple) and key[0] == "child"
            ]
            self.assertTrue(any("openPhotoPanel" in child.keys for child in binding_children))
            self.assertEqual(
                old_base.named("openPhotoPanel")[2].raw,
                new_base.named("openPhotoPanel")[2].raw,
            )
            base_keys = "\n".join(map(str, click.keys + toggle.keys + destroy.keys))
            for required in ("createPetVirtualEntityWithPetId", "checkCanExploreSwitch"):
                self.assertIn(required, base_keys)
            self.assertNotIn("addRepeatTimer", base_keys)
            self.assertNotIn("removeTimer", base_keys)
            self.assertNotIn("safeDestroy", destroy.keys)
            self.assertNotIn("setModelVisible", destroy.keys)

            update = new_pets.named("checkAndResendExploreRequest")[2]
            response = new_pets.named("RPC_SC_OnControlToFollow")[2]
            cleanup = new_pets.named("checkCanExploreSwitch")[2]
            request_pet = new_pets.named("requestSwitchToPet")[2]
            teardown = new_pets.named("destroy")[2]
            joined = "\n".join(map(str, update.keys + response.keys + cleanup.keys + request_pet.keys + teardown.keys))
            for required in ("createPetVirtualEntityWithPetId", "safeDestroy", "setModelVisible",
                             "setCurPetVisible", "SetTransformPosition", "GetPositionAgentPosEx",
                             "SetTransformRotation", "GetPositionAgentRotationEx", "isMoving",
                             "playAnimation", "RunLoop", "Idle", "Common.Const.PlayableConst"):
                self.assertIn(required, joined)
            self.assertIn("RPC_CS_StartControll", request_pet.keys)
            self.assertEqual(
                old_pets.named("requestSwitchToPlayer")[2].raw,
                new_pets.named("requestSwitchToPlayer")[2].raw,
            )
            self.assertNotIn("RPC_CS_StopControll", joined)
            self.assertNotIn("switchControl", joined)
            self.assertNotIn("controlEntity", joined)
            self.assertEqual(len(old_base.functions), len(new_base.functions))
            self.assertEqual(len(old_pets.functions), len(new_pets.functions))

            for item in before.infolist():
                self.assertEqual(item.header_offset, after.getinfo(item.filename).header_offset)


if __name__ == "__main__":
    unittest.main()
