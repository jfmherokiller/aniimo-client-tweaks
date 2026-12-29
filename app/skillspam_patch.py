"""Exact-size no-cooldown + no-cost ability patch ("skill spam").

Mirrors Aniimor's source-level ``tool/skillspam_patch.py`` as an exact-size
bytecode patch on the two cast gates in ``AbilityComponent``:

* ``checkAbilityCd`` returns ``true`` from a ``nocd`` knob before
  ``ability:isInCd()`` is consulted, so no ability ever reports a cooldown.
  The ``nocd`` local survives in the debug payload and is the idempotency
  marker (same convention as speedstam's ``infstam``).
* ``checkAbilityCost`` returns ``(true, nil)`` from a ``nocost`` knob right
  after its nil guard -- the reference tool's insertion point -- so EP, SP,
  item, rogue and water costs never gate a cast. ``nocost`` is the marker.

Both gates are read only inside ``canCastAbility``; the RPC_* cast path and
server-side validation are untouched, so this is a client-local quality
change exactly like the speedstam patch. The exact-size budget is balanced
with debug-stripped donors plus a local-name padding knob (reusing
``speedstam_patch._balanced_replacements``), and the transform re-checks
that the decompiled source reproduces the shipped methods before patching,
so stale sources fail closed instead of guessing offsets.
"""
import argparse
import io
import json
import sys
import zipfile
from pathlib import Path

from archive_patch import md5, read_json, replace_entry
from bytecode_edit import Chunk
from hud_hide_probe import _assemble
from luajit_base import PatchError, need
from luajit_compile import compile_source
from speedstam_patch import _balanced_replacements

ENTRY = "xfs/luascripts/Common/Components/AbilityComponent.lua"
ENTRIES = (ENTRY,)

NOCD_MARKER = "nocd"
NOCOST_MARKER = "nocost"
EDITED = ("checkAbilityCd", "checkAbilityCost")

# Debug donors ordered by descending strippable size (measured on build 4263658).
# The balance search tries fewest donors first, then list order, then smallest
# padding; donors are raw-swapped from the shipped chunk, so decompile-fidelity
# losses elsewhere in the entry never matter.
SKILLSPAM_DONORS = (
    "calcHitActionTimelineIdAndImpulse", "checkCanCastAbility",
    "checkCharacterStateCastAbilityValid", "initNorAtkAbilityList", "doAbilityCast",
    "setActionMask", "init", "refreshTimeDilationTimers", "onAbilityActivate",
    "checkHitTargetSet", "refreshAllAbilityInvalidReasons", "castAbilityOnTarget",
    "getSwitchSkill", "returnCombatContext", "castAbilityInternal", "updateHitBoxParam",
    "castAbilityNoTarget", "addHitTargetActorId", "ctor", "checkHitTargetCd",
    "castAbilityOnPosRot", "getVirtualCastAbilityId", "getCombatContextFromCache",
    "switchSkill", "destroy", "scheduleTimeDilationTimer", "addHitTargetCd",
    "activateSpreadAnnularSectors",
)


def _compile_skillspam(source_root, xlua_path, padding):
    """Compile AbilityComponent with both cast-gate guards at the given padding."""
    path = Path(source_root) / ENTRY
    source = path.read_text(encoding="utf-8")
    nocd_knob = NOCD_MARKER + "_" * padding
    nocost_knob = NOCOST_MARKER + "_" * padding

    cd_old = ("function AbilityComponent:checkAbilityCd(abilityId)\n"
              "\tlocal ability = self:getAbility(abilityId)\n"
              "\n"
              "\tif ability == nil then\n"
              "\t\treturn false\n"
              "\tend\n"
              "\n"
              "\treturn not ability:isInCd()\n"
              "end\n")
    cd_new = ("function AbilityComponent:checkAbilityCd(abilityId)\n"
              "\tlocal ability = self:getAbility(abilityId)\n"
              "\n"
              "\tif ability == nil then\n"
              "\t\treturn false\n"
              "\tend\n"
              "\n"
              "\tlocal %s = true\n"
              "\tif %s then return true end\n"
              "\treturn not ability:isInCd()\n"
              "end\n" % (nocd_knob, nocd_knob))
    need(source.count(cd_old) == 1, "AbilityComponent:checkAbilityCd body changed.")
    source = source.replace(cd_old, cd_new, 1)

    cost_old = ("function AbilityComponent:checkAbilityCost(abilityId)\n"
                "\tlocal ability = self:getAbility(abilityId)\n"
                "\n"
                "\tif ability == nil then\n"
                "\t\treturn false, nil\n"
                "\tend\n"
                "\n")
    cost_new = cost_old + ("\tlocal %s = true\n"
                           "\tif %s then return true end\n"
                           "\n" % (nocost_knob, nocost_knob))
    need(source.count(cost_old) == 1, "AbilityComponent:checkAbilityCost head changed.")
    source = source.replace(cost_old, cost_new, 1)

    chunk = Chunk(compile_source(source, "@" + path.as_posix(), str(xlua_path)))
    return {"checkAbilityCd": chunk.named("checkAbilityCd")[2],
            "checkAbilityCost": chunk.named("checkAbilityCost")[2]}


def _skillspam_patcher(compile_at):
    def patch(data):
        chunk = Chunk(data)
        cd = chunk.named("checkAbilityCd")[2]
        cost = chunk.named("checkAbilityCost")[2]
        if NOCD_MARKER.encode() in cd.raw and NOCOST_MARKER.encode() in cost.raw:
            return data, "equal"
        replacements = _balanced_replacements(chunk, EDITED, compile_at,
                                              SKILLSPAM_DONORS, "AbilityComponent")
        result = _assemble(chunk, replacements)
        checked = Chunk(result)
        checked_cd = checked.named("checkAbilityCd")[2]
        checked_cost = checked.named("checkAbilityCost")[2]
        need(NOCOST_MARKER.encode() in checked_cost.raw and NOCD_MARKER.encode() in checked_cd.raw,
             "Skill-spam marker verification failed.")
        need(checked_cd.keys == cd.keys, "checkAbilityCd constants changed unexpectedly.")
        need(checked_cost.keys == cost.keys, "checkAbilityCost constants changed unexpectedly.")
        edited_indices = (chunk.named("checkAbilityCd")[1], chunk.named("checkAbilityCost")[1])
        for index, raw in replacements.items():
            if index not in edited_indices:
                need(raw == chunk.functions[index].encode(), "Donor debug strip mismatch.")
        return result, "patched"
    return patch


def transform(archive, index, source_root=None, xlua_path=None):
    """Apply no-cooldown + no-cost ability spam, exact-size."""
    need(source_root is not None and xlua_path is not None,
         "Skillspam patch requires source and xLua paths.")
    meta = read_json(index)
    need(meta.get("CMDataMD5") == md5(archive) and meta.get("CMDataLen") == len(archive),
         "Archive/index mismatch.")
    with zipfile.ZipFile(io.BytesIO(archive)) as package:
        original = package.read(ENTRY)
    cd = Chunk(original).named("checkAbilityCd")[2]
    cost = Chunk(original).named("checkAbilityCost")[2]
    cd_equal = NOCD_MARKER.encode() in cd.raw
    cost_equal = NOCOST_MARKER.encode() in cost.raw
    detail = {"mode": "skillspam", "entries": list(ENTRIES), "build": meta.get("CMVersion")}
    if cd_equal and cost_equal:
        return archive, index, {"state": "equal", **detail}
    need(cd_equal == cost_equal, "Partial skillspam patch detected.")
    # Fidelity gate: the decompiled source must reproduce the shipped methods,
    # otherwise the build is unknown and we fail closed instead of guessing.
    path = Path(source_root) / ENTRY
    compiled = Chunk(compile_source(path.read_text(encoding="utf-8"),
                                    "@" + path.as_posix(), str(xlua_path)))
    for name in EDITED:
        need(compiled.named(name)[2].encode() == Chunk(original).named(name)[2].encode(),
             name + " decompile is not faithful for this build.")
    patched, _ = _skillspam_patcher(
        lambda padding: _compile_skillspam(source_root, xlua_path, padding))(original)
    new_archive, working_index = replace_entry(archive, index, patched, ENTRY)
    need(len(new_archive) == len(archive), "Skillspam patch changed archive size.")
    new_index = index
    pairs = [(md5(archive), md5(new_archive)), (md5(original), md5(patched))]
    for before, after in pairs:
        old_hash, new_hash = before.encode(), after.encode()
        need(new_index.count(old_hash) == 1, "Skillspam hash is not unique.")
        new_index = new_index.replace(old_hash, new_hash, 1)
    need(len(new_index) == len(index), "Skillspam patch changed index size.")
    need(read_json(new_index).get("CMDataMD5") == md5(new_archive),
         "Skillspam archive hash was not updated.")
    return new_archive, new_index, {"state": "patched", **detail}


def _patch_inputs(root):
    """Prefer the verified decompile of the live build; fall back to the audited tree."""
    xlua_path = root / "Aniimo_Data/Plugins/x86_64/xlua.dll"
    need(xlua_path.is_file(), "Aniimo xLua runtime is missing.")
    decompiled = root / "modding/docs/decompiled"
    for relative in ("Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts.xdt",
                     "Aniimo_Data/cvs/res/lua/LuaScripts.xdt"):
        index = root / relative
        if index.is_file():
            build = read_json(index.read_bytes()).get("CMVersion")
            candidate = decompiled / str(build)
            if build is not None and candidate.is_dir():
                return candidate, xlua_path
            break
    source_root = root / "modding/tools/Aniimor/client"
    need(source_root.is_dir(), "Audited Aniimor source tree is missing from modding/tools.")
    return source_root, xlua_path


def main():
    parser = argparse.ArgumentParser(description="Aniimo skillspam patch")
    parser.add_argument("action", choices=("check", "install", "restore"))
    parser.add_argument("--game-dir", required=True, type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    import installer
    installer.VERSION = "0.7.0-skillspam"
    installer.STATE = ".aniimo-skillspam"
    installer.transform = transform
    installer.patch_inputs = _patch_inputs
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