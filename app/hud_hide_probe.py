"""Exact-size probe that hides the active HpUI widget on C."""
import argparse
import json
import sys
from pathlib import Path

from bytecode_edit import Chunk, uleb
from input_probe import HUD_ENTRIES, _callback, transform_with_patcher
from luajit_base import need
from luajit_compile import compile_source

TARGET_ENTRY = HUD_ENTRIES[0]
ORIGINAL_SHAPE = "shapeShifting"
HIDDEN_SHAPE = "s"
ORIGINAL_EFFECT = "triggerSwitchEffect"
SHORT_EFFECT = "triggerSwitchEffe"
need((len(ORIGINAL_SHAPE) - len(HIDDEN_SHAPE)) +
     (len(ORIGINAL_EFFECT) - len(SHORT_EFFECT)) == 14,
     "HUD-hide probe compensation must be 14 bytes.")


def _constant(text):
    data = text.encode()
    return uleb(len(data) + 5) + data


def _assemble(chunk, replacements):
    out = bytearray(chunk.header)
    for index, function in enumerate(chunk.functions):
        raw = replacements.get(index, function.raw)
        out += uleb(len(raw)) + raw
    out += b"\0"
    result = bytes(out)
    need(len(result) == len(chunk.data), "HUD-hide probe changed script size.")
    return result


def _compiled_callback(source_root, xlua_path):
    source_path = Path(source_root) / TARGET_ENTRY
    source = source_path.read_text(encoding="utf-8")
    old = "\t\t\tself:shapeShifting()"
    new = "\t\t\tself.uWidget:SetActive(false)"
    need(source.count(old) == 1, "Readable HUD source callback is missing or ambiguous.")
    compiled = Chunk(compile_source(source.replace(old, new), "@" + source_path.as_posix(), xlua_path))
    binding = compiled.named("setKeyBinding")[2]
    matches = [
        compiled.functions[key[1]]
        for key in binding.keys
        if isinstance(key, tuple) and key[0] == "child"
        and "phase" in compiled.functions[key[1]].keys
        and "Performed" in compiled.functions[key[1]].keys
        and "uWidget" in compiled.functions[key[1]].keys
        and "SetActive" in compiled.functions[key[1]].keys
    ]
    need(len(matches) == 1, "Compiled HUD-hide callback is missing or ambiguous.")
    return matches[0]


def _patcher(compiled_callback):
    def patch_script(data):
        chunk = Chunk(data)
        try:
            chunk.named(HIDDEN_SHAPE)
            chunk.named(SHORT_EFFECT)
            binding = chunk.named("setKeyBinding")[2]
            need(any(isinstance(key, tuple) and key[0] == "child"
                     and "uWidget" in chunk.functions[key[1]].keys
                     and "SetActive" in chunk.functions[key[1]].keys
                     for key in binding.keys), "Partial HUD-hide probe detected.")
            return data, "equal"
        except ValueError:
            pass

        callback_index, callback = _callback(chunk, ORIGINAL_SHAPE)
        need(len(compiled_callback.raw) - len(callback.raw) == 14,
             "Compiled HUD-hide callback has an unexpected size.")
        shape_parent, _, _ = chunk.named(ORIGINAL_SHAPE)
        effect_parent, _, _ = chunk.named(ORIGINAL_EFFECT)
        replacements = {callback_index: compiled_callback.raw}
        for index, old, new in (
            (shape_parent, ORIGINAL_SHAPE, HIDDEN_SHAPE),
            (effect_parent, ORIGINAL_EFFECT, SHORT_EFFECT),
        ):
            raw = replacements.get(index, chunk.functions[index].raw)
            old_constant, new_constant = _constant(old), _constant(new)
            need(raw.count(old_constant) == 1, old + " registration is missing or ambiguous.")
            replacements[index] = raw.replace(old_constant, new_constant, 1)

        result = _assemble(chunk, replacements)
        check = Chunk(result)
        check.named(HIDDEN_SHAPE)
        check.named(SHORT_EFFECT)
        binding = check.named("setKeyBinding")[2]
        need(any(isinstance(key, tuple) and key[0] == "child"
                 and "uWidget" in check.functions[key[1]].keys
                 and "SetActive" in check.functions[key[1]].keys
                 for key in binding.keys), "HUD-hide callback verification failed.")
        return result, "patched"
    return patch_script


def transform(archive, index, source_root=None, xlua_path=None):
    need(source_root is not None and xlua_path is not None, "HUD-hide probe requires source and xLua paths.")
    callback = _compiled_callback(source_root, xlua_path)
    return transform_with_patcher(
        archive, index, _patcher(callback), "hpui-hide-probe", (TARGET_ENTRY,)
    )


def main():
    parser = argparse.ArgumentParser(description="Aniimo HpUI hide-on-C callback probe")
    parser.add_argument("action", choices=("check", "install", "restore"))
    parser.add_argument("--game-dir", required=True, type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    import installer
    installer.VERSION = "0.3.5-hpui-hide-probe"
    installer.STATE = ".aniimo-client-tweaks-hpui-hide-probe"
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
