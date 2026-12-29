"""Astra fallback probe that visually follows the player with the current pet."""
import argparse
import json
import sys
from pathlib import Path

from ark_photo_probe import (BALANCED_ACTION, ENTRY, ORIGINAL_ACTION,
                             ORIGINAL_BALANCE, SWITCH_ACTION)
from bytecode_edit import Chunk
from hud_hide_probe import _assemble, _constant
from input_probe import transform_with_patcher
from luajit_base import need
from luajit_compile import compile_source

OLD_ACTION = '''function BaseLDComponent:onClickPhotoBtn(preset, snapshot)
\tif self:isInNpcDuel() then
\t\treturn
\tend

\tif LuaUIUtils.checkFuncForbidden(Const.FUNCTION_IDS.TAKEPHOTO) then
\t\tpg.global.ui.tips:showTextTip(pg.getGameString("FUNCTION_CANT_STATE"))

\t\treturn
\tend

\tself:openPhotoPanel(preset, snapshot)
end'''

NEW_ACTION = '''function BaseLDComponent:onClickPhotoBtn(preset, snapshot)
\tlocal me = pg.me
\tlocal pet = me:getCurPetEntity()
\tif not pet then return end
\tif self._lt then
\t\tself._lt = nil
\t\tme:setModelVisible(127, true)
\t\tpet:refreshFollowState()
\t\treturn
\tend
\tself._lt = pet
\tme:setModelVisible(127, false)
\tpet.eModel.followEntity = me.eModel
\tpet.eModel.enableFollow = true
\tpet.eModel.checkFollowVisible = false
end'''


def _compiled_action(source_root, xlua_path):
    source_path = Path(source_root) / ENTRY
    source = source_path.read_text(encoding="utf-8")
    need(source.count(OLD_ACTION) == 1, "Readable photo action is missing or ambiguous.")
    compiled = Chunk(compile_source(
        source.replace(OLD_ACTION, NEW_ACTION), "@" + source_path.as_posix(), xlua_path
    ))
    action = compiled.named("onClickPhotoBtn")[2]
    expected = {"pg", "me", "getCurPetEntity", "_lt", "setModelVisible",
                "refreshFollowState", "eModel", "followEntity", "enableFollow",
                "checkFollowVisible"}
    need(expected.issubset(set(action.keys)), "Compiled local pet action is incomplete.")
    return action


def _patcher(compiled_action):
    def patch_script(data):
        chunk = Chunk(data)
        _, binding_index, binding = chunk.named("bindBtnPhotoEvents")
        _, action_index, action = chunk.named("onClickPhotoBtn")
        if (SWITCH_ACTION in binding.keys and BALANCED_ACTION in binding.keys and
                "_lt" in action.keys and "followEntity" in action.keys):
            return data, "equal"

        need(len(compiled_action.raw) == len(action.raw),
             "Compiled local pet action must exactly fill the original prototype.")
        binding_raw = binding.raw
        for old, new in ((ORIGINAL_ACTION, SWITCH_ACTION),
                         (ORIGINAL_BALANCE, BALANCED_ACTION)):
            old_constant, new_constant = _constant(old), _constant(new)
            need(binding_raw.count(old_constant) == 1,
                 old + " binding is missing or ambiguous.")
            binding_raw = binding_raw.replace(old_constant, new_constant, 1)
        need(len(binding_raw) == len(binding.raw), "Fallback binding size changed.")

        result = _assemble(chunk, {
            binding_index: binding_raw,
            action_index: compiled_action.raw,
        })
        checked = Chunk(result)
        checked_binding = checked.named("bindBtnPhotoEvents")[2]
        checked_action = checked.named("onClickPhotoBtn")[2]
        need(SWITCH_ACTION in checked_binding.keys and "followEntity" in checked_action.keys,
             "Local pet follow verification failed.")
        return result, "patched"
    return patch_script


def transform(archive, index, source_root=None, xlua_path=None):
    need(source_root is not None and xlua_path is not None,
         "Pet follow probe requires source and xLua paths.")
    action = _compiled_action(source_root, xlua_path)
    return transform_with_patcher(
        archive, index, _patcher(action), "ark-pet-follow-probe", (ENTRY,)
    )


def main():
    parser = argparse.ArgumentParser(description="Aniimo Astra local pet-follow probe")
    parser.add_argument("action", choices=("check", "install", "restore"))
    parser.add_argument("--game-dir", required=True, type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    import installer
    installer.VERSION = "0.4.0-ark-pet-follow-probe"
    installer.STATE = ".aniimo-client-tweaks-ark-pet-follow-probe"
    installer.transform = transform
    result = {"check": installer.check, "install": installer.install,
              "restore": installer.restore}[args.action](args.game_dir)
    print(json.dumps(result, indent=2) if args.json else result)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:
        print("ERROR: " + str(error), file=sys.stderr)
        sys.exit(1)
