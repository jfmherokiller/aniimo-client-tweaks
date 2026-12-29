"""Exact-size raw SwitchPet probe that hides the local player model."""
import argparse
import json
import sys
from pathlib import Path

from bytecode_edit import Chunk
from hud_hide_probe import _assemble, _constant
from hud_model_probe import TARGET_ENTRY, _compiled_callback
from input_probe import _callback, transform_with_patcher
from luajit_base import need

ORIGINAL_ACTION = "Hud/SwitchPet"
RAW_ACTION = "Bind/SwitchPet"
RENAMES = {
    "shapeShifting": "z",
    "triggerSwitchEffect": "q",
    "triggerSwitchFailedEffect": "fai",
}
need(len(RAW_ACTION) - len(ORIGINAL_ACTION) == 1, "Raw action delta changed.")
need(sum(len(old) - len(new) for old, new in RENAMES.items()) == 52,
     "Raw model probe compensation must be 52 raw bytes.")


def _patcher(compiled_callback):
    def patch_script(data):
        chunk = Chunk(data)
        try:
            for renamed in RENAMES.values():
                chunk.named(renamed)
            _, _, binding = chunk.named("setKeyBinding")
            need(RAW_ACTION in binding.keys and ORIGINAL_ACTION not in binding.keys,
                 "Partial raw-model probe detected.")
            need(any(isinstance(key, tuple) and key[0] == "child"
                     and "getCurShowStatusEntity" in chunk.functions[key[1]].keys
                     and "setModelVisible" in chunk.functions[key[1]].keys
                     for key in binding.keys), "Partial raw-model callback detected.")
            return data, "equal"
        except ValueError:
            pass

        callback_index, callback = _callback(chunk, "shapeShifting")
        need(len(compiled_callback.raw) - len(callback.raw) == 50,
             "Compiled model-hide callback has an unexpected size.")
        _, binding_index, binding = chunk.named("setKeyBinding")
        replacements = {callback_index: compiled_callback.raw}

        binding_raw = binding.raw
        old_action, new_action = _constant(ORIGINAL_ACTION), _constant(RAW_ACTION)
        need(binding_raw.count(old_action) == 1, "HUD SwitchPet action is missing or ambiguous.")
        replacements[binding_index] = binding_raw.replace(old_action, new_action, 1)

        for old, new in RENAMES.items():
            parent_index, _, _ = chunk.named(old)
            raw = replacements.get(parent_index, chunk.functions[parent_index].raw)
            old_constant, new_constant = _constant(old), _constant(new)
            need(raw.count(old_constant) == 1, old + " registration is missing or ambiguous.")
            replacements[parent_index] = raw.replace(old_constant, new_constant, 1)

        result = _assemble(chunk, replacements)
        check = Chunk(result)
        for renamed in RENAMES.values():
            check.named(renamed)
        _, _, checked_binding = check.named("setKeyBinding")
        need(RAW_ACTION in checked_binding.keys and ORIGINAL_ACTION not in checked_binding.keys,
             "Raw SwitchPet action verification failed.")
        need(any(isinstance(key, tuple) and key[0] == "child"
                 and "getCurShowStatusEntity" in check.functions[key[1]].keys
                 and "setModelVisible" in check.functions[key[1]].keys
                 for key in checked_binding.keys), "Raw-model callback verification failed.")
        return result, "patched"
    return patch_script


def transform(archive, index, source_root=None, xlua_path=None):
    need(source_root is not None and xlua_path is not None, "Raw model probe requires source and xLua paths.")
    callback = _compiled_callback(source_root, xlua_path)
    return transform_with_patcher(
        archive, index, _patcher(callback), "hpui-raw-model-probe", (TARGET_ENTRY,)
    )


def main():
    parser = argparse.ArgumentParser(description="Aniimo raw SwitchPet player-model probe")
    parser.add_argument("action", choices=("check", "install", "restore"))
    parser.add_argument("--game-dir", required=True, type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    import installer
    installer.VERSION = "0.3.7-hpui-raw-model-probe"
    installer.STATE = ".aniimo-client-tweaks-hpui-raw-model-probe"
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
