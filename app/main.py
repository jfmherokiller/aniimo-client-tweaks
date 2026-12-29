"""Command-line installer for Aniimo Client Tweaks."""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from installer import VERSION, check, install, restore
from platform_windows import discover_games


def main():
    parser = argparse.ArgumentParser(description="Aniimo Client Tweaks " + VERSION)
    parser.add_argument("action", choices=("check", "install", "restore"))
    parser.add_argument("--game-dir", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    root = args.game_dir
    if root is None:
        found = discover_games()
        if len(found) != 1:
            raise ValueError("Select the game directory with --game-dir.")
        root = found[0]

    result = {"check": check, "install": install, "restore": restore}[args.action](root)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(result["state"])
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:
        print("ERROR: " + str(error), file=sys.stderr)
        sys.exit(1)
