"""Identify which desktop HUD variant receives SwitchPet input."""
import argparse
import json
import sys
from pathlib import Path

from input_probe import HUD_ENTRIES, patch_script, transform_with_patcher

TARGET_ENTRY = HUD_ENTRIES[0]


def transform(archive, index, _source_root=None, _xlua_path=None):
    return transform_with_patcher(
        archive, index, patch_script, "hpui-variant-probe", (TARGET_ENTRY,)
    )


def main():
    parser = argparse.ArgumentParser(description="Aniimo HpUI-only SwitchPet callback probe")
    parser.add_argument("action", choices=("check", "install", "restore"))
    parser.add_argument("--game-dir", required=True, type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    import installer
    installer.VERSION = "0.3.4-hpui-variant-probe"
    installer.STATE = ".aniimo-client-tweaks-hpui-probe"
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
