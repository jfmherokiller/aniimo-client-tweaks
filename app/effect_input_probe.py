"""Exact-size C-input probe using Aniimo's existing switch HUD effect."""
import argparse
import json
import sys
from pathlib import Path

from bytecode_edit import Chunk, uleb
from input_probe import HUD_ENTRIES, _callback, transform_with_patcher
from luajit_base import need

ORIGINAL_SHAPE = "shapeShifting"
RENAMED_SHAPE = "shapeSh"
EFFECT_METHOD = "triggerSwitchEffect"
need(len(EFFECT_METHOD) - len(ORIGINAL_SHAPE) == len(ORIGINAL_SHAPE) - len(RENAMED_SHAPE),
     "Effect probe constant lengths must balance exactly.")


def _assemble(chunk, replacements):
    out = bytearray(chunk.header)
    for index, function in enumerate(chunk.functions):
        raw = replacements.get(index, function.raw)
        out += uleb(len(raw)) + raw
    out += b"\0"
    result = bytes(out)
    need(len(result) == len(chunk.data), "Effect probe changed script size.")
    return result


def patch_script(data):
    chunk = Chunk(data)
    try:
        _callback(chunk, EFFECT_METHOD)
        chunk.named(RENAMED_SHAPE)
        return data, "equal"
    except ValueError:
        pass

    callback_index, callback = _callback(chunk, ORIGINAL_SHAPE)
    shape_parent_index, _, _ = chunk.named(ORIGINAL_SHAPE)
    original = ORIGINAL_SHAPE.encode()
    effect = EFFECT_METHOD.encode()
    renamed = RENAMED_SHAPE.encode()
    original_constant = uleb(len(original) + 5) + original
    effect_constant = uleb(len(effect) + 5) + effect
    renamed_constant = uleb(len(renamed) + 5) + renamed
    need(callback.raw.count(original_constant) == 1, "Callback target is missing or ambiguous.")
    parent = chunk.functions[shape_parent_index]
    need(parent.raw.count(original_constant) == 1, "Shape method registration is missing or ambiguous.")

    replacements = {
        callback_index: callback.raw.replace(original_constant, effect_constant, 1),
        shape_parent_index: parent.raw.replace(original_constant, renamed_constant, 1),
    }
    result = _assemble(chunk, replacements)
    check = Chunk(result)
    _callback(check, EFFECT_METHOD)
    check.named(RENAMED_SHAPE)
    try:
        check.named(ORIGINAL_SHAPE)
    except ValueError:
        pass
    else:
        raise ValueError("Original callback route still exists.")
    return result, "patched"


def transform(archive, index, _source_root=None, _xlua_path=None):
    return transform_with_patcher(archive, index, patch_script, "effect-input-probe")


def main():
    parser = argparse.ArgumentParser(description="Aniimo exact-size visible C-input effect probe")
    parser.add_argument("action", choices=("check", "install", "restore"))
    parser.add_argument("--game-dir", required=True, type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    import installer
    installer.VERSION = "0.3.3-effect-input-probe"
    installer.STATE = ".aniimo-client-tweaks-effect-probe"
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
