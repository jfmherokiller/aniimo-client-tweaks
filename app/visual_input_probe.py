"""Size-preserving visual probe for Astra SwitchPet delivery."""
import argparse
import json
import sys
from pathlib import Path

from bytecode_edit import Chunk
from input_probe import _callback, transform_with_patcher
from luajit_base import need

ORIGINAL_METHOD = "shapeShifting"
VISUAL_METHOD = "initFuseState"
ORIGINAL_GATE = "canSwitch"
VISIBLE_GATE = "transform"
ORIGINAL_ANIMATION = "VX_Node_HUD_HP_PC_PetToPeople"
VISIBLE_ANIMATION = "VX_Node_HUD_HP_PC_PeopleToPet"
need(len(ORIGINAL_METHOD) == len(VISUAL_METHOD), "Callback probe must preserve size.")
need(len(ORIGINAL_GATE) == len(VISIBLE_GATE), "Visual gate probe must preserve size.")
need(len(ORIGINAL_ANIMATION) == len(VISIBLE_ANIMATION), "Visual animation probe must preserve size.")


def _replace_function_raw(data, function, old, new, label):
    old_bytes, new_bytes = old.encode(), new.encode()
    need(function.raw.count(old_bytes) == 1, label + " constant is not unique.")
    replacement = function.raw.replace(old_bytes, new_bytes, 1)
    need(data.count(function.raw) == 1, label + " prototype is not unique.")
    return data.replace(function.raw, replacement, 1)


def patch_script(data):
    chunk = Chunk(data)
    try:
        _callback(chunk, VISUAL_METHOD)
        visual = chunk.named(VISUAL_METHOD)[2]
        need(VISIBLE_GATE in visual.keys and ORIGINAL_GATE not in visual.keys and
             VISIBLE_ANIMATION in visual.keys and ORIGINAL_ANIMATION not in visual.keys,
             "Partial visual input probe detected.")
        return data, "equal"
    except ValueError:
        pass

    _, callback = _callback(chunk, ORIGINAL_METHOD)
    visual = chunk.named(VISUAL_METHOD)[2]
    need(ORIGINAL_GATE in visual.keys and VISIBLE_GATE not in visual.keys and
         ORIGINAL_ANIMATION in visual.keys and VISIBLE_ANIMATION not in visual.keys,
         "Visual probe gate or animation is changed or ambiguous.")
    result = _replace_function_raw(data, callback, ORIGINAL_METHOD, VISUAL_METHOD, "callback")
    result = _replace_function_raw(result, visual, ORIGINAL_GATE, VISIBLE_GATE, "visual gate")
    updated_visual = Chunk(result).named(VISUAL_METHOD)[2]
    result = _replace_function_raw(result, updated_visual, ORIGINAL_ANIMATION, VISIBLE_ANIMATION,
                                   "visual animation")
    need(len(result) == len(data), "Visual input probe changed script size.")

    check = Chunk(result)
    _callback(check, VISUAL_METHOD)
    checked_visual = check.named(VISUAL_METHOD)[2]
    need(VISIBLE_GATE in checked_visual.keys and ORIGINAL_GATE not in checked_visual.keys and
         VISIBLE_ANIMATION in checked_visual.keys and ORIGINAL_ANIMATION not in checked_visual.keys,
         "Visual input probe verification failed.")
    check.named(ORIGINAL_METHOD)
    return result, "patched"


def transform(archive, index, _source_root=None, _xlua_path=None):
    return transform_with_patcher(archive, index, patch_script, "visual-input-probe")


def main():
    parser = argparse.ArgumentParser(description="Aniimo size-preserving visual C-input probe")
    parser.add_argument("action", choices=("check", "install", "restore"))
    parser.add_argument("--game-dir", required=True, type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    import installer
    installer.VERSION = "0.3.2-visual-input-probe"
    installer.STATE = ".aniimo-client-tweaks-visual-probe"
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
