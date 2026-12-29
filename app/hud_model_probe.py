"""Exact-size probe that hides the locally shown player model on C."""
import argparse
import json
import sys
from pathlib import Path

from bytecode_edit import Chunk
from hud_hide_probe import _assemble, _constant
from input_probe import HUD_ENTRIES, _callback, transform_with_patcher
from luajit_base import need
from luajit_compile import compile_source

TARGET_ENTRY = HUD_ENTRIES[0]
RENAMES = {
    "shapeShifting": "z",
    "triggerSwitchEffect": "q",
    "triggerSwitchFailedEffect": "fail",
}
need(sum(len(old) - len(new) for old, new in RENAMES.items()) == 51,
     "Model probe compensation must be 51 raw bytes.")


def _compiled_callback(source_root, xlua_path):
    source_path = Path(source_root) / TARGET_ENTRY
    source = source_path.read_text(encoding="utf-8")
    old = "\t\t\tself:shapeShifting()"
    new = "\t\t\tself:getCurShowStatusEntity():setModelVisible(127, false)"
    need(source.count(old) == 1, "Readable HUD source callback is missing or ambiguous.")
    compiled = Chunk(compile_source(source.replace(old, new), "@" + source_path.as_posix(), xlua_path))
    binding = compiled.named("setKeyBinding")[2]
    matches = [
        compiled.functions[key[1]]
        for key in binding.keys
        if isinstance(key, tuple) and key[0] == "child"
        and "phase" in compiled.functions[key[1]].keys
        and "Performed" in compiled.functions[key[1]].keys
        and "getCurShowStatusEntity" in compiled.functions[key[1]].keys
        and "setModelVisible" in compiled.functions[key[1]].keys
    ]
    need(len(matches) == 1, "Compiled model-hide callback is missing or ambiguous.")
    return matches[0]


def _patcher(compiled_callback):
    def patch_script(data):
        chunk = Chunk(data)
        try:
            for renamed in RENAMES.values():
                chunk.named(renamed)
            binding = chunk.named("setKeyBinding")[2]
            need(any(isinstance(key, tuple) and key[0] == "child"
                     and "getCurShowStatusEntity" in chunk.functions[key[1]].keys
                     and "setModelVisible" in chunk.functions[key[1]].keys
                     for key in binding.keys), "Partial model-hide probe detected.")
            return data, "equal"
        except ValueError:
            pass

        callback_index, callback = _callback(chunk, "shapeShifting")
        need(len(compiled_callback.raw) - len(callback.raw) == 50,
             "Compiled model-hide callback has an unexpected size.")
        replacements = {callback_index: compiled_callback.raw}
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
        binding = check.named("setKeyBinding")[2]
        need(any(isinstance(key, tuple) and key[0] == "child"
                 and "getCurShowStatusEntity" in check.functions[key[1]].keys
                 and "setModelVisible" in check.functions[key[1]].keys
                 for key in binding.keys), "Model-hide callback verification failed.")
        return result, "patched"
    return patch_script


def transform(archive, index, source_root=None, xlua_path=None):
    need(source_root is not None and xlua_path is not None, "Model probe requires source and xLua paths.")
    callback = _compiled_callback(source_root, xlua_path)
    return transform_with_patcher(
        archive, index, _patcher(callback), "hpui-model-probe", (TARGET_ENTRY,)
    )


def main():
    parser = argparse.ArgumentParser(description="Aniimo HpUI hide-player-model C probe")
    parser.add_argument("action", choices=("check", "install", "restore"))
    parser.add_argument("--game-dir", required=True, type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    import installer
    installer.VERSION = "0.3.6-hpui-model-probe"
    installer.STATE = ".aniimo-client-tweaks-hpui-model-probe"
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
