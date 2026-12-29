import re
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from source_patch import ENTRIES, patch_source_texts
from luajit_compile import compile_source
from bytecode_edit import Chunk


class SourcePatchTests(unittest.TestCase):
    def setUp(self):
        self.source_root = ROOT.parents[2] / "modding/tools/Aniimor/client"
        self.original = {
            entry: (self.source_root / entry).read_text(encoding="utf-8-sig")
            for entry in ENTRIES
        }

    def test_restricted_path_is_visual_only_and_normal_path_is_preserved(self):
        patched, detail = patch_source_texts(self.original)
        pets = patched[ENTRIES[0]]
        hud = patched[ENTRIES[1]]
        fuse = patched[ENTRIES[2]]

        self.assertEqual("patched", detail["state"])
        self.assertIn("function ClientPetsComponent:isForbidControlPet()", pets)
        self.assertIn("function ClientPetsComponent:enterRestrictedLocalTwining()", pets)
        self.assertIn("function ClientPetsComponent:exitRestrictedLocalTwining(petEntity)", pets)
        self.assertIn("virtualEntityUtils.createPetVirtualEntityWithPetId", pets)
        self.assertIn("if proxy then\n\t\tClientUtils.safeDestroy(proxy)\n\tend", pets)
        self.assertIn("CSEntityManager:GetPositionAgentByActorId(self.actorId)", pets)
        self.assertIn("self:setModelVisible(RESTRICTED_LOCAL_TWINE_VISIBLE_KEY, false)", pets)
        self.assertIn("petEntity:setModelVisible(RESTRICTED_LOCAL_TWINE_VISIBLE_KEY, false)", pets)

        helper = pets[pets.index("function ClientPetsComponent:isRestrictedLocalTwining()"):
                      pets.index("function ClientPetsComponent:getPetActivityDispatching")]
        for forbidden in ("serverMsg", "controlEntity", "switchToPet", "switchControl", "RPC_"):
            self.assertNotIn(forbidden, helper)

        for source in (hud, fuse):
            local_exit = source.index("pg.me:isRestrictedLocalTwining()")
            restricted_entry = source.index("pg.me:shouldUseRestrictedLocalTwining()", local_exit)
            normal_entry = source.index("pg.me:requestSwitchToPet", restricted_entry)
            self.assertLess(local_exit, restricted_entry)
            self.assertLess(restricted_entry, normal_entry)

    def test_restricted_ark_scene_bypasses_hud_can_switch_gate(self):
        patched, _ = patch_source_texts(self.original)
        pets = patched[ENTRIES[0]]

        self.assertIn("function ClientPetsComponent:shouldUseRestrictedLocalTwining()", pets)
        self.assertIn("function ClientPetsComponent:canEnterRestrictedLocalTwining()", pets)
        self.assertIn(
            "return self:isForbidControlPet() or self:checkArkSceneState()",
            pets,
        )
        restricted_condition = pets[
            pets.index("function ClientPetsComponent:canEnterRestrictedLocalTwining()"):
            pets.index("function ClientPetsComponent:enterRestrictedLocalTwining()")
        ]
        self.assertIn("self:checkPetControlUnlock()", restricted_condition)
        self.assertNotIn("checkModuleEnable", restricted_condition)

        restricted_entry = pets[
            pets.index("function ClientPetsComponent:enterRestrictedLocalTwining()"):
            pets.index("function ClientPetsComponent:exitRestrictedLocalTwining")
        ]
        self.assertIn("[Const.ARK_STATE_NAME] = true", restricted_entry)
        self.assertIn(
            "self:checkStatus(ConflictTypes.CT_CONTROL_PET, true, restrictedExcludeStates)",
            restricted_entry,
        )
        self.assertIn(
            "petEntity:checkStatus(ConflictTypes.CT_BE_CONTROL_PET, true, restrictedExcludeStates)",
            restricted_entry,
        )
        self.assertNotIn("petEntity:checkBeControlPet()", restricted_entry)

        for source, component in (
            (patched[ENTRIES[1]], "HpUIComponent"),
            (patched[ENTRIES[2]], "HpFuseUIComponent"),
        ):
            shape_start = source.index(f"function {component}:shapeShifting()")
            shape_end = source.index(f"function {component}:performSwitchPet()", shape_start)
            shape = source[shape_start:shape_end]
            local_route = shape.index("pg.me:shouldUseRestrictedLocalTwining()")
            linked_gate = shape.index("ClientUtils.checkLinkedCondition()")
            can_switch_gate = shape.index("self.canSwitch")
            self.assertLess(local_route, linked_gate)
            self.assertLess(linked_gate, can_switch_gate)

    def test_diagnostic_build_traces_raw_input_and_local_entry(self):
        patched, _ = patch_source_texts(self.original)
        pets = patched[ENTRIES[0]]
        self.assertIn("[ACT-DIAG] module ClientPetsComponent", pets)
        for marker in (
            "[ACT-DIAG] enter:start",
            "[ACT-DIAG] enter:blocked-player",
            "[ACT-DIAG] enter:blocked-controller",
            "[ACT-DIAG] enter:blocked-state",
            "[ACT-DIAG] enter:blocked-pet",
            "[ACT-DIAG] enter:blocked-space",
            "[ACT-DIAG] enter:blocked-proxy",
            "[ACT-DIAG] enter:success",
        ):
            self.assertIn(marker, pets)

        for source, component in (
            (patched[ENTRIES[1]], "HpUIComponent"),
            (patched[ENTRIES[2]], "HpFuseUIComponent"),
        ):
            binding_start = source.index(f"function {component}:setKeyBinding()")
            binding_end = source.index(f"function {component}:shapeShifting()", binding_start)
            binding = source[binding_start:binding_end]
            self.assertIn(f"[ACT-DIAG] module {component}", source)
            self.assertIn('actionPath = "Bind/SwitchPet"', binding)
            self.assertIn(f"[ACT-DIAG] raw-switch {component}", binding)
            self.assertIn(f"[ACT-DIAG] hud-switch {component}", binding)
            self.assertIn(f"[ACT-DIAG] shape {component}", source[binding_end:])

    def test_patched_sources_compile_and_helpers_have_no_network_calls(self):
        game_root = ROOT.parents[2]
        xlua = game_root / "Aniimo_Data/Plugins/x86_64/xlua.dll"
        patched, _ = patch_source_texts(self.original)

        chunks = {}
        for entry, source in patched.items():
            chunk_name = re.match(r"-- chunkname: (.+)", source).group(1)
            chunks[entry] = Chunk(compile_source(source, chunk_name, xlua))

        pets = chunks[ENTRIES[0]]
        for method in ("isRestrictedLocalTwining", "shouldUseRestrictedLocalTwining", "canEnterRestrictedLocalTwining", "enterRestrictedLocalTwining", "exitRestrictedLocalTwining"):
            function = pets.named(method)[2]
            for forbidden in ("serverMsg", "controlEntity", "switchToPet", "switchControl"):
                self.assertNotIn(forbidden, function.keys)
            self.assertFalse(any(isinstance(key, str) and key.startswith("RPC_") for key in function.keys))

        for entry in ENTRIES[1:]:
            function = chunks[entry].named("switchControlPet")[2]
            self.assertIn("enterRestrictedLocalTwining", function.keys)
            self.assertIn("exitRestrictedLocalTwining", function.keys)
            self.assertIn("requestSwitchToPet", function.keys)
            self.assertIn("requestSwitchToPlayer", function.keys)

    def test_source_patch_is_idempotent(self):
        once, _ = patch_source_texts(self.original)
        twice, detail = patch_source_texts(once)
        self.assertEqual(once, twice)
        self.assertEqual("equal", detail["state"])


if __name__ == "__main__":
    unittest.main()
