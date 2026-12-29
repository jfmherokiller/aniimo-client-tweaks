"""Size-preserving C-input probe for Aniimo HUD callbacks."""
import argparse
import io
import json
import sys
import zipfile
from pathlib import Path

from archive_patch import md5, read_json, replace_entry, sha
from bytecode_edit import Chunk
from luajit_base import need

HUD_ENTRIES = (
    "xfs/luascripts/Guis/Panels/HudV2/BaseComponent/HpUIComponent.lua",
    "xfs/luascripts/Guis/Panels/HudV2/BaseComponent/HpFuseUIComponent.lua",
)
ORIGINAL_METHOD = "shapeShifting"
PROBE_METHOD = "ACTDiagCPress"
need(len(ORIGINAL_METHOD) == len(PROBE_METHOD), "Probe method must preserve bytecode size.")


def _callback(chunk, method):
    _, _, binding = chunk.named("setKeyBinding")
    matches = []
    for key in binding.keys:
        if isinstance(key, tuple) and key[0] == "child":
            child = chunk.functions[key[1]]
            if "phase" in child.keys and "Performed" in child.keys and method in child.keys:
                matches.append((key[1], child))
    need(len(matches) == 1, "SwitchPet callback is missing or ambiguous.")
    return matches[0]


def patch_script(data):
    chunk = Chunk(data)
    try:
        _callback(chunk, PROBE_METHOD)
        return data, "equal"
    except ValueError:
        pass
    index, callback = _callback(chunk, ORIGINAL_METHOD)
    old = ORIGINAL_METHOD.encode()
    new = PROBE_METHOD.encode()
    need(callback.raw.count(old) == 1, "Callback method constant is not unique.")
    patched_callback = callback.raw.replace(old, new, 1)
    need(data.count(callback.raw) == 1, "Callback prototype bytes are not unique.")
    result = data.replace(callback.raw, patched_callback, 1)
    need(len(result) == len(data), "Input probe changed script size.")
    check = Chunk(result)
    _callback(check, PROBE_METHOD)
    need(ORIGINAL_METHOD in check.named("shapeShifting")[2].keys or check.named("shapeShifting"),
         "Original shapeShifting method was damaged.")
    return result, "patched"


def transform_with_patcher(archive, index, patcher, mode, entries=HUD_ENTRIES):
    meta = read_json(index)
    need(meta.get("CMDataMD5") == md5(archive) and meta.get("CMDataLen") == len(archive),
         "Archive/index mismatch.")
    with zipfile.ZipFile(io.BytesIO(archive)) as package:
        originals = {entry: package.read(entry) for entry in entries}
    patched = {}
    states = {}
    for entry, data in originals.items():
        patched[entry], states[entry] = patcher(data)

    detail = {"mode": mode, "entries": list(entries), "build": meta.get("CMVersion")}
    if all(state == "equal" for state in states.values()):
        return archive, index, {"state": "equal", **detail}

    need(all(state == "patched" for state in states.values()), "Partial input probe detected.")
    new_archive, working_index = archive, index
    for entry in entries:
        new_archive, working_index = replace_entry(new_archive, working_index, patched[entry], entry)
    need(len(new_archive) == len(archive), "Input probe changed archive size.")

    new_index = index
    replacements = [(md5(archive), md5(new_archive))]
    replacements.extend((md5(originals[entry]), md5(patched[entry])) for entry in entries)
    for before, after in replacements:
        old_hash, new_hash = before.encode(), after.encode()
        need(new_index.count(old_hash) == 1, "Input-probe hash is not unique in the index.")
        new_index = new_index.replace(old_hash, new_hash, 1)
    need(len(new_index) == len(index), "Input probe changed index size.")
    updated = read_json(new_index)
    need(updated.get("CMDataMD5") == md5(new_archive), "Input-probe archive hash was not updated.")
    return new_archive, new_index, {"state": "patched", **detail}


def transform(archive, index, _source_root=None, _xlua_path=None):
    return transform_with_patcher(archive, index, patch_script, "input-probe")


def main():
    parser = argparse.ArgumentParser(description="Aniimo size-preserving C-input probe")
    parser.add_argument("action", choices=("check", "install", "restore"))
    parser.add_argument("--game-dir", required=True, type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    import installer
    installer.VERSION = "0.3.0-input-probe"
    installer.STATE = ".aniimo-client-tweaks-input-probe"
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
