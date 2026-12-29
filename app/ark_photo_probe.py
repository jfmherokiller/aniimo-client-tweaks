"""Route SwitchPet through Ark's inherited photo HUD binding."""
import argparse
import json
import sys
from pathlib import Path

from bytecode_edit import Chunk, uleb
from input_probe import transform_with_patcher
from luajit_base import need

ENTRY = "xfs/luascripts/Guis/Panels/HudV2/BaseLayoutComponent/BaseLDComponent.lua"
ORIGINAL_ACTION = "Hud/QuickPhoto"
SWITCH_ACTION = "Hud/SwitchPet"
ORIGINAL_BALANCE = "Hud/Snapshot"
BALANCED_ACTION = "Hud/Snapshott"
need(len(ORIGINAL_ACTION) + len(ORIGINAL_BALANCE) ==
     len(SWITCH_ACTION) + len(BALANCED_ACTION), "Photo probe strings must balance.")


def _constant(text):
    data = text.encode()
    return uleb(len(data) + 5) + data


def patch_script(data):
    chunk = Chunk(data)
    function = chunk.named("bindBtnPhotoEvents")[2]
    if (SWITCH_ACTION in function.keys and BALANCED_ACTION in function.keys and
            ORIGINAL_ACTION not in function.keys and ORIGINAL_BALANCE not in function.keys):
        return data, "equal"
    need(ORIGINAL_ACTION in function.keys and ORIGINAL_BALANCE in function.keys,
         "Photo binding is changed or ambiguous.")
    result = function.raw
    for old, new in ((ORIGINAL_ACTION, SWITCH_ACTION),
                     (ORIGINAL_BALANCE, BALANCED_ACTION)):
        old_constant, new_constant = _constant(old), _constant(new)
        need(result.count(old_constant) == 1, old + " constant is missing or ambiguous.")
        result = result.replace(old_constant, new_constant, 1)
    need(len(result) == len(function.raw), "Photo binding probe changed function size.")
    need(data.count(function.raw) == 1, "Photo binding prototype is not unique.")
    patched = data.replace(function.raw, result, 1)
    need(len(patched) == len(data), "Photo binding probe changed script size.")
    checked = Chunk(patched).named("bindBtnPhotoEvents")[2]
    need(SWITCH_ACTION in checked.keys and BALANCED_ACTION in checked.keys,
         "Photo binding probe verification failed.")
    return patched, "patched"


def transform(archive, index, _source_root=None, _xlua_path=None):
    return transform_with_patcher(
        archive, index, patch_script, "ark-photo-input-probe", (ENTRY,)
    )


def main():
    parser = argparse.ArgumentParser(description="Aniimo Ark SwitchPet-to-photo input probe")
    parser.add_argument("action", choices=("check", "install", "restore"))
    parser.add_argument("--game-dir", required=True, type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    import installer
    installer.VERSION = "0.3.8-ark-photo-input-probe"
    installer.STATE = ".aniimo-client-tweaks-ark-photo-probe"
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
