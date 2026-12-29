"""Extract and decompile the mod's target Lua entries for the live build.

Writes readable source under modding/docs/decompiled/<build>/ (mirroring the xfs tree),
so the patch generator can compile replacements from source that matches the shipped
bytecode. Development tooling only; not a player dependency.
"""
import json
import pathlib
import re
import subprocess
import sys
import zipfile

MOD = pathlib.Path(__file__).resolve().parents[1]
ROOT = MOD.parents[2]
TOOLS = ROOT / "modding/tools"
sys.path.insert(0, str(TOOLS / "Aniimor/tool/decompiler"))
from remap import remap_file  # noqa: E402

ENTRIES = (
    "xfs/luascripts/Guis/Panels/HudV2/BaseLayoutComponent/BaseLDComponent.lua",
    "xfs/luascripts/Entities/SpaceEntities/PlayerComponent/ClientPetsComponent.lua",
    "xfs/luascripts/Entities/SpaceEntities/CommonComponent/ClientStaminaComponent.lua",
    "xfs/luascripts/Common/Ability/Attribute/ActorCombatAttribute.lua",
    "xfs/luascripts/Common/Components/AbilityComponent.lua",
)


def main():
    lua = ROOT / "Aniimo_Data/StreamingAssets/cvs/res/lua"
    build = json.loads((lua / "LuaScripts.xdt").read_bytes())["CMVersion"]
    out = ROOT / f"modding/docs/decompiled/{build}"
    work = out / "_bytecode"
    with zipfile.ZipFile(lua / "LuaScripts.xdf") as package:
        for entry in ENTRIES:
            raw = work / "game" / entry
            std = work / "standard" / entry
            src = out / entry
            for p in (raw, std, src):
                p.parent.mkdir(parents=True, exist_ok=True)
            raw.write_bytes(package.read(entry))
            remap_file(str(raw), str(std))
            subprocess.run([sys.executable, str(TOOLS / "luajit-decompiler/main.py"),
                            "-f", str(std), "-o", str(src)], check=True)
            # ljd prints anonymous functions as ``function ()``; normalize to the
            # conventional spelling the patch anchors use. Syntax-neutral in Lua.
            text = src.read_text(encoding="utf-8")
            text = re.sub(r"\bfunction \(", "function(", text)
            # ljd drops consecutive nil call arguments: ``f(a, nil, , b)``. Restore them.
            while re.search(r"([(,])\s*,", text):
                text = re.sub(r"([(,])(\s*),", r"\1\2nil,", text)
            # ...and trailing nils: ``return nil, `` / ``f(a, )``.
            text = re.sub(r"(?m)^(\s*return .*,)[ \t]*$", r"\1 nil", text)
            text = re.sub(r",[ \t]*\)", ", nil)", text)
            src.write_text(text, encoding="utf-8", newline="\n")
            print(build, entry, src.stat().st_size)


if __name__ == "__main__":
    main()
