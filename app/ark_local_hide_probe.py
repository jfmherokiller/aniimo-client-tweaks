"""Astra fallback SwitchPet probe with local-only player hiding."""
import argparse
import json
import struct
import sys
from pathlib import Path

from ark_photo_probe import (BALANCED_ACTION, ENTRY, ORIGINAL_ACTION,
                             ORIGINAL_BALANCE, SWITCH_ACTION)
from bytecode_edit import Chunk, abc, uleb
from input_probe import transform_with_patcher
from luajit_base import need

PADDING_OLD = "FUNCTION_CANT_STATE"
PADDING_NEW = "FUNCTION_CANT_STATE_______"


def _constant(text):
    data = text.encode()
    return uleb(len(data) + 5) + data


def _replace_key(function, old, new):
    need(old in function.keys and new not in function.keys, old + " key is changed or ambiguous.")
    old_constant, new_constant = _constant(old), _constant(new)
    need(function.constants.count(old_constant) == 1, old + " constant is missing or ambiguous.")
    function.constants = function.constants.replace(old_constant, new_constant, 1)
    function.keys[function.keys.index(old)] = new


def _replace_raw_constant(raw, old, new):
    old_constant, new_constant = _constant(old), _constant(new)
    need(raw.count(old_constant) == 1, old + " constant is missing or ambiguous.")
    return raw.replace(old_constant, new_constant, 1)


def patch_script(data):
    chunk = Chunk(data)
    _, binding_index, binding = chunk.named("bindBtnPhotoEvents")
    _, action_index, action = chunk.named("onClickPhotoBtn")
    if (SWITCH_ACTION in binding.keys and BALANCED_ACTION in binding.keys and
            "me" in action.keys and "setModelVisible" in action.keys and
            PADDING_NEW in action.keys):
        return data, "equal"

    binding_raw = _replace_raw_constant(binding.raw, ORIGINAL_ACTION, SWITCH_ACTION)
    binding_raw = _replace_raw_constant(binding_raw, ORIGINAL_BALANCE, BALANCED_ACTION)

    action_raw = _replace_raw_constant(action.raw, "global", "me")
    action_raw = _replace_raw_constant(action_raw, "checkFuncForbidden", "setModelVisible")
    action_raw = _replace_raw_constant(action_raw, PADDING_OLD, PADDING_NEW)
    keys = list(action.keys)
    keys[keys.index("global")] = "me"
    keys[keys.index("checkFuncForbidden")] = "setModelVisible"
    keys[keys.index(PADDING_OLD)] = PADDING_NEW
    pg_key = keys.index("pg")
    me_key = keys.index("me")
    visible_key = keys.index("setModelVisible")
    need(action.frame >= 8 and len(action.code) >= 8, "Photo action has insufficient bytecode space.")
    new_prefix = [
        abc(57, 3, 0, pg_key),
        abc(54, 3, 3, me_key),
        abc(18, 5, 0, 3),
        abc(54, 3, 3, visible_key),
        abc(41, 6, 0, 127),
        abc(43, 7, 0, 1),
        abc(66, 3, 1, 4),
        abc(75, 0, 0, 1),
    ]
    old_code = struct.pack("<" + "I" * len(action.code), *action.code)
    new_code = struct.pack("<" + "I" * len(action.code), *(new_prefix + action.code[8:]))
    need(action_raw.count(old_code) == 1, "Photo action code is not unique.")
    action_raw = action_raw.replace(old_code, new_code, 1)
    need(len(binding_raw) == len(binding.raw) and len(action_raw) == len(action.raw),
         "Local-hide prototype size changed.")
    need(data.count(binding.raw) == 1 and data.count(action.raw) == 1,
         "Local-hide target prototype is not unique.")
    result = data.replace(binding.raw, binding_raw, 1).replace(action.raw, action_raw, 1)
    need(len(result) == len(data), "Local-hide probe changed script size.")
    checked = Chunk(result)
    checked_binding = checked.named("bindBtnPhotoEvents")[2]
    checked_action = checked.named("onClickPhotoBtn")[2]
    need(SWITCH_ACTION in checked_binding.keys and "setModelVisible" in checked_action.keys,
         "Local-hide probe verification failed.")
    return result, "patched"


def transform(archive, index, _source_root=None, _xlua_path=None):
    return transform_with_patcher(
        archive, index, patch_script, "ark-local-hide-probe", (ENTRY,)
    )


def main():
    parser = argparse.ArgumentParser(description="Aniimo Astra local-only SwitchPet hide probe")
    parser.add_argument("action", choices=("check", "install", "restore"))
    parser.add_argument("--game-dir", required=True, type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    import installer
    installer.VERSION = "0.3.9-ark-local-hide-probe"
    installer.STATE = ".aniimo-client-tweaks-ark-local-hide-probe"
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
