"""Exact-size speed and stamina patch: infinite stamina, player-only double speed.

Two entries ride the same decompile -> compile -> balance -> .apd pipeline as the
cutscene visual-persistence probe. Both edits are client-local reads:

* ``ClientStaminaComponent:costStamina`` returns before the entity's stamina is
  touched, so the local player never spends any. The ``infstam`` local survives in
  the debug payload and is the idempotency marker.
* ``ActorCombatAttribute:getRawSpeed`` doubles the attribute value only when
  ``self.entity == pg.me`` -- the single movement-speed choke point every speed
  getter reads. The ``me`` and ``entity`` constants are the idempotency marker.

Exact-size budgets are balanced with debug-stripped donors plus a local-name
padding knob, mirroring the cutscene probe's ``_balanced_pets_replacements``.
The transform re-checks that the decompiled sources reproduce the shipped methods
before patching, so stale sources fail closed instead of guessing offsets.
"""
import argparse
import io
import itertools
import json
import sys
import zipfile
from pathlib import Path

from archive_patch import md5, read_json, replace_entry
from bytecode_edit import Chunk, uleb
from hud_hide_probe import _assemble
from luajit_base import PatchError, need
from luajit_compile import compile_source

STAMINA_ENTRY = "xfs/luascripts/Entities/SpaceEntities/CommonComponent/ClientStaminaComponent.lua"
ATTRIBUTE_ENTRY = "xfs/luascripts/Common/Ability/Attribute/ActorCombatAttribute.lua"
ENTRIES = (STAMINA_ENTRY, ATTRIBUTE_ENTRY)

STAMINA_MARKER = "infstam"
ATTRIBUTE_MARKERS = ("me", "entity")

# Debug donors ordered by ascending strippable size (measured on build 4263658).
# The balance search tries fewest donors first, then list order, then smallest
# padding; donors are raw-swapped from the shipped chunk, so decompile-fidelity
# losses elsewhere in the entry never matter.
STAMINA_DONORS = ("onLeaveSpace", "recoverStamina", "start", "checkEndofStamina",
                  "notifyStaminaCostModeChanged", "isFlightStaminaCostEnabled",
                  "prepareStaminaQueryData", "checkFullStamina", "setFastCarryEggStaminaState",
                  "updateStaminaMoveDirectionRate", "onStaminaCurChange", "getOneDashCost",
                  "setStaminaLocked", "judgeStaminaInCombat", "checkFlyingSkillAndCast",
                  "onEnterSpace", "getStaminaData", "clearStaminaTickData", "restoreLockedStamina",
                  "staminaQueryEnterCost", "getStaminaStateData", "onStaminaExhausted",
                  "leaveSpeedBurstOnStaminaExhausted", "staminaQueryTickCost", "ctor",
                  "needClearTickCost", "updateStaminaTags", "checkStaminaCost",
                  "changeStaminaTickData", "queryStaminaConfig", "tick")
ATTRIBUTE_DONORS = ("clear", "getLossHp", "getGroupAttribute", "getCurWater", "getHp",
                    "getMaxBp", "getMaxSp", "getMaxStamina", "getMaxTempEp", "getMaxTp",
                    "getRawAttribValue", "getTempEp", "getTurnSpeed", "getRawAttribRatioValue",
                    "getAddSpIncRatio", "getBp", "getMaxHp", "getMaxWater", "getTempTp", "getTp",
                    "getAvailableMaxEp", "getAvailableMaxHp", "getAvailableMaxMp", "getAvailableMaxSp",
                    "getAvailableMaxStamina", "getAvailableMaxTp", "getAvailableMaxWater",
                    "getCurBp", "getCurEp", "getCurHp", "getCurMp", "getCurSp", "getCurStamina",
                    "getCurTempEp", "getCurTp", "getLossHpRatio", "getLossMpRatio", "getLossSpRatio",
                    "getLossStaminaRatio", "getLossTpRatio", "getLossWaterRatio", "getMaxHpRatio",
                    "getMaxMpRatio", "getMaxSpRatio", "getMaxStaminaRatio", "getMaxTpRatio",
                    "getMaxWaterRatio", "getMp", "getMpPercent", "getRawAttribRatio", "getSpPercent",
                    "getStaminaPercent", "getTpPercent", "getWaterPercent", "isAttributeActive",
                    "setActive", "setAvailableMaxEp", "setAvailableMaxHp", "setAvailableMaxMp",
                    "setAvailableMaxSp", "setAvailableMaxStamina", "setAvailableMaxTp",
                    "setAvailableMaxWater", "setMaxEp", "setMaxHp", "setMaxMp", "setMaxSp",
                    "setMaxStamina", "setMaxTempEp", "setMaxTp", "setMaxWater", "setMp", "setSp",
                    "setStamina", "setTp", "setWater", "getAddEpIncRatio", "getSprintSpeedRatio",
                    "getStaminaCostRatio", "dumpSingleGroupAttrToTable", "notifyAttributeChange",
                    "setAttribute", "getRunSpeed", "getWalkSpeed", "getSprintSpeed",
                    "getCrouchSpeed", "getSprintSpeedRaw", "getWalkSpeedRaw")

MAX_BALANCE_PADDING = 512


def _serialized(raw):
    return len(uleb(len(raw))) + len(raw)


def _compile_stamina(source_root, xlua_path, padding):
    path = Path(source_root) / STAMINA_ENTRY
    source = path.read_text(encoding="utf-8")
    marker = "function ClientStaminaComponent:costStamina(stateTag, staminaTag, cost)\n"
    knob = STAMINA_MARKER + "_" * padding
    guard = "\tlocal %s = true\n\tif %s then return end\n" % (knob, knob)
    need(source.count(marker) == 1, "ClientStaminaComponent:costStamina signature changed.")
    source = source.replace(marker, marker + guard, 1)
    chunk = Chunk(compile_source(source, "@" + path.as_posix(), str(xlua_path)))
    return {"costStamina": chunk.named("costStamina")[2]}


def _compile_attribute(source_root, xlua_path, padding):
    path = Path(source_root) / ATTRIBUTE_ENTRY
    source = path.read_text(encoding="utf-8")
    old_body = ("function ActorCombatAttribute:getRawSpeed(attributeId)\n"
                "\treturn self.actorInterface:getConfigData()[AttributeConst.ID2NAME[attributeId]] or 0\n"
                "end\n")
    knob = "v" + "_" * padding
    body = ("function ActorCombatAttribute:getRawSpeed(attributeId)\n"
            "\tlocal %s = self.actorInterface:getConfigData()[AttributeConst.ID2NAME[attributeId]] or 0\n"
            "\tif pg.me and self.entity == pg.me then\n"
            "\t\t%s = %s * 2.0\n"
            "\tend\n"
            "\treturn %s\n"
            "end\n" % (knob, knob, knob, knob))
    need(source.count(old_body) == 1, "ActorCombatAttribute:getRawSpeed body changed.")
    source = source.replace(old_body, body, 1)
    chunk = Chunk(compile_source(source, "@" + path.as_posix(), str(xlua_path)))
    return {"getRawSpeed": chunk.named("getRawSpeed")[2]}


def _balanced_replacements(original, names, compile_at, donors, label):
    """Find exact-size replacements: fewest stripped donors first, then smallest padding.

    ``compile_at(padding)`` returns ``{name: method}`` for the edited methods. Donors
    are raw-swapped from ``original`` (the shipped chunk) with their debug payloads
    stripped, freeing bytes for the larger edited method.
    """
    old_total = sum(_serialized(original.named(name)[2].raw) for name in names)
    donor_rows = []
    for name in donors:
        try:
            index = original.named(name)[1]
        except ValueError:
            continue
        method = original.functions[index]
        stripped = method.encode()
        if stripped != method.raw:
            donor_rows.append((name, index, method.raw, stripped))
    cache = {}

    def choices_at(padding):
        if padding not in cache:
            compiled = compile_at(padding)
            cache[padding] = [(original.named(name)[1], method.raw, method.encode())
                              for name, method in compiled.items()]
        return cache[padding]

    for donor_count in range(0, len(donor_rows) + 1):
        for selected in itertools.combinations(donor_rows, donor_count):
            donor_delta = sum(_serialized(s) - _serialized(r) for _, _, r, s in selected)
            if sum(_serialized(s) for _, _, s in choices_at(0)) + donor_delta > old_total:
                continue  # even fully stripped replacements overshoot; padding only adds
            for padding in range(MAX_BALANCE_PADDING + 1):
                choices = choices_at(padding)
                # Padding only adds bytes and the stripped total is padding-invariant,
                # so once the full form overshoots the budget no later padding can help.
                if sum(_serialized(full) for _, full, _ in choices) + donor_delta > old_total:
                    break
                for changed_mask in range(1 << len(choices)):
                    replacements, total = {}, 0
                    for bit, (index, full, stripped) in enumerate(choices):
                        raw = stripped if changed_mask & (1 << bit) else full
                        replacements[index] = raw
                        total += _serialized(raw)
                    if total + donor_delta == old_total:
                        for _, index, _, stripped in selected:
                            replacements[index] = stripped
                        return replacements
    raise ValueError("Could not balance exact-size budget for " + label + ".")


def _stamina_patcher(compile_at):
    def patch(data):
        chunk = Chunk(data)
        cost = chunk.named("costStamina")[2]
        if STAMINA_MARKER.encode() in cost.raw:
            return data, "equal"
        replacements = _balanced_replacements(chunk, ("costStamina",), compile_at,
                                              STAMINA_DONORS, "ClientStaminaComponent")
        result = _assemble(chunk, replacements)
        checked = Chunk(result)
        checked_cost = checked.named("costStamina")[2]
        need(STAMINA_MARKER.encode() in checked_cost.raw,
             "Infinite-stamina marker verification failed.")
        need(checked_cost.keys == cost.keys, "costStamina constants changed unexpectedly.")
        for index, raw in replacements.items():
            if index != chunk.named("costStamina")[1]:
                need(raw == chunk.functions[index].encode(), "Donor debug strip mismatch.")
        return result, "patched"
    return patch


def _attribute_patcher(compile_at):
    def patch(data):
        chunk = Chunk(data)
        speed = chunk.named("getRawSpeed")[2]
        if all(marker in speed.keys for marker in ATTRIBUTE_MARKERS):
            return data, "equal"
        replacements = _balanced_replacements(chunk, ("getRawSpeed",), compile_at,
                                              ATTRIBUTE_DONORS, "ActorCombatAttribute")
        result = _assemble(chunk, replacements)
        checked = Chunk(result)
        checked_speed = checked.named("getRawSpeed")[2]
        need(all(marker in checked_speed.keys for marker in ATTRIBUTE_MARKERS),
             "Player-only speed marker verification failed.")
        for index, raw in replacements.items():
            if index != chunk.named("getRawSpeed")[1]:
                need(raw == chunk.functions[index].encode(), "Donor debug strip mismatch.")
        return result, "patched"
    return patch


def transform(archive, index, source_root=None, xlua_path=None):
    """Apply infinite stamina and player-only double speed, exact-size."""
    need(source_root is not None and xlua_path is not None,
         "Speedstam patch requires source and xLua paths.")
    meta = read_json(index)
    need(meta.get("CMDataMD5") == md5(archive) and meta.get("CMDataLen") == len(archive),
         "Archive/index mismatch.")
    with zipfile.ZipFile(io.BytesIO(archive)) as package:
        originals = {entry: package.read(entry) for entry in ENTRIES}
    stam_cost = Chunk(originals[STAMINA_ENTRY]).named("costStamina")[2]
    attr_speed = Chunk(originals[ATTRIBUTE_ENTRY]).named("getRawSpeed")[2]
    stam_equal = STAMINA_MARKER.encode() in stam_cost.raw
    attr_equal = all(marker in attr_speed.keys for marker in ATTRIBUTE_MARKERS)
    detail = {"mode": "speedstam", "entries": list(ENTRIES), "build": meta.get("CMVersion")}
    if stam_equal and attr_equal:
        return archive, index, {"state": "equal", **detail}
    need(not stam_equal and not attr_equal, "Partial speedstam patch detected.")
    # Fidelity gate: the decompiled sources must reproduce the shipped methods,
    # otherwise the build is unknown and we fail closed instead of guessing.
    for entry, name in ((STAMINA_ENTRY, "costStamina"), (ATTRIBUTE_ENTRY, "getRawSpeed")):
        path = Path(source_root) / entry
        compiled = Chunk(compile_source(path.read_text(encoding="utf-8"),
                                        "@" + path.as_posix(), str(xlua_path)))
        need(compiled.named(name)[2].encode() == Chunk(originals[entry]).named(name)[2].encode(),
             name + " decompile is not faithful for this build.")
    patchers = {STAMINA_ENTRY: _stamina_patcher(
                    lambda padding: _compile_stamina(source_root, xlua_path, padding)),
                ATTRIBUTE_ENTRY: _attribute_patcher(
                    lambda padding: _compile_attribute(source_root, xlua_path, padding))}
    patched = {}
    for entry in ENTRIES:
        patched[entry], _ = patchers[entry](originals[entry])
    new_archive, working_index = archive, index
    for entry in ENTRIES:
        new_archive, working_index = replace_entry(new_archive, working_index, patched[entry], entry)
    need(len(new_archive) == len(archive), "Speedstam patch changed archive size.")
    new_index = index
    pairs = [(md5(archive), md5(new_archive))]
    pairs.extend((md5(originals[entry]), md5(patched[entry])) for entry in ENTRIES)
    for before, after in pairs:
        old_hash, new_hash = before.encode(), after.encode()
        need(new_index.count(old_hash) == 1, "Speedstam hash is not unique.")
        new_index = new_index.replace(old_hash, new_hash, 1)
    need(len(new_index) == len(index), "Speedstam patch changed index size.")
    need(read_json(new_index).get("CMDataMD5") == md5(new_archive),
         "Speedstam archive hash was not updated.")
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
    parser = argparse.ArgumentParser(description="Aniimo speedstam patch")
    parser.add_argument("action", choices=("check", "install", "restore"))
    parser.add_argument("--game-dir", required=True, type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    import installer
    installer.VERSION = "0.6.0-speedstam"
    installer.STATE = ".aniimo-speedstam"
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