"""Exact-size persistent visual-pet probe for cutscene untwining."""
import argparse
import io
import itertools
import json
import re
import sys
import zipfile
from pathlib import Path

from archive_patch import md5, read_json, replace_entry
from ark_photo_probe import ORIGINAL_ACTION, SWITCH_ACTION
from bytecode_edit import Chunk, uleb
from hud_hide_probe import _assemble, _constant
from luajit_base import PatchError, need
from luajit_compile import compile_source

BASE_ENTRY = "xfs/luascripts/Guis/Panels/HudV2/BaseLayoutComponent/BaseLDComponent.lua"
PETS_ENTRY = "xfs/luascripts/Entities/SpaceEntities/PlayerComponent/ClientPetsComponent.lua"
ENTRIES = (BASE_ENTRY, PETS_ENTRY)
BASE_METHODS = ("onClickPhotoBtn", "refreshPhotoBtnState", "onDestroy")
# onDestroy is only a same-behavior byte donor; from build 4263658 BaseLDComponent no longer
# defines it (inherited), and the padding knob absorbs the difference.
OPTIONAL_BASE_METHODS = ("onDestroy",)


def base_methods(chunk):
    """BASE_METHODS present in this BaseLDComponent chunk; required ones must exist."""
    present = []
    for name in BASE_METHODS:
        try:
            chunk.named(name)
        except PatchError:
            need(name in OPTIONAL_BASE_METHODS, name + " BaseLD method is missing.")
            continue
        present.append(name)
    return tuple(present)
PETS_METHODS = ("start", "checkCanExploreSwitch", "checkAndResendExploreRequest",
                "RPC_SC_OnControlToFollow", "requestSwitchToPet", "destroy")
DONOR_METHODS = ("RPC_SC_OnPetChangeTemplate", "switchToPet", "switchToPetByIndex",
                 "requestQuickLinkPet", "RPC_SC_OnControlToControl",
                 "onExitSwitchExploreEntSuccess")
# Symbols the restricted (local-only) additions must never reference.
FORBIDDEN = ("serverMsg", "sendSwitchControlRequest", "switchToPet", "switchControl",
             "controlEntity", "RPC_CS_StartControll", "RPC_CS_StopControll",
             "RPC_CS_StartExploreControll", "RPC_CS_StopExploreControll")


def _method_pattern(class_name, name):
    # A top-level method ends at its first column-0 ``end``; nested blocks are indented.
    # This is independent of blank-line layout, which differs between decompilers.
    return rf"(?m)^function {class_name}:{name}\(.*?\nend(?=\n|\Z)"


def _replace_method(source, class_name, name, replacement, final_return=None):
    result, count = re.subn(_method_pattern(class_name, name), lambda _: replacement, source,
                            count=1, flags=re.S)
    need(count == 1 and len(re.findall(_method_pattern(class_name, name), source, flags=re.S)) == 1,
         name + " source method is missing or ambiguous.")
    return result


def _edit_method(source, class_name, name, insertion):
    pattern = _method_pattern(class_name, name)
    need(len(re.findall(pattern, source, flags=re.S)) == 1, name + " source method is ambiguous.")
    match = re.search(pattern, source, flags=re.S)
    need(match is not None, name + " source method is missing.")
    method = match.group(0)
    need(method.endswith("\nend"), name + " source method has an unexpected ending.")
    return source[:match.start()] + method[:-4] + insertion + "\nend" + source[match.end():]


def _base_replacements(padding):
    return {
        "onClickPhotoBtn": f'''function BaseLDComponent:onClickPhotoBtn(preset{"_" * padding}, snapshot)\n\tif snapshot then return self:openPhotoPanel(preset, true) end\n\tlocal me = pg.me\n\tif me._p then\n\t\tme:checkCanExploreSwitch()\n\t\treturn\n\tend\n\tlocal pet = me:getCurPetEntity()\n\tif pet then\n\t\tme._p = require("Utils.ClientVirtualEntityUtils").createPetVirtualEntityWithPetId(pet.id, true)\n\t\tme:checkAndResendExploreRequest()\n\tend\nend''',
        "refreshPhotoBtnState": '''function BaseLDComponent:refreshPhotoBtnState()\n\treturn pg.me:checkAndResendExploreRequest()\nend''',
        "onDestroy": '''function BaseLDComponent:onDestroy()\n\treturn HudBaseComponent.onDestroy(self)\nend''',
    }


def _button_child(chunk, method_name):
    binding = chunk.named("bindBtnPhotoEvents")[2]
    need("luaClick" in binding.keys, "Photo-button luaClick binding is missing.")
    start = binding.keys.index("luaClick") + 1
    matches = []
    for key in binding.keys[start:]:
        if isinstance(key, tuple) and key[0] == "child":
            child = chunk.functions[key[1]]
            if method_name in child.keys:
                matches.append((key[1], child))
            break
    need(len(matches) == 1, "Photo-button callback is missing or ambiguous.")
    return matches[0]


def _compile_base(source_root, xlua_path, original):
    source_path = Path(source_root) / BASE_ENTRY
    base_source = source_path.read_text(encoding="utf-8")
    old_listener = '''\tself:bindHotKeyPerform("Hud/QuickPhoto", function()\n\t\tself:onClickPhotoBtn()\n\tend, self.btnEnterPhotoUButton.gameObject, "Hud/QuickPhoto")'''
    new_listener = '''\tself:bindHotKeyPerform("Hud/SwitchPet", function()\n\t\tself:onClickPhotoBtn()\n\tend, self.btnEnterPhotoUButton.gameObject, "Hud/Snapshot")'''
    need(base_source.count(old_listener) == 1, "QuickPhoto listener source is missing or ambiguous.")
    base_source = base_source.replace(old_listener, new_listener, 1)
    old_display = '\tself.btnEnterPhotoHotKeyContent:SetHotKeyPaths("Hud/QuickPhoto")'
    new_display = '\tself.btnEnterPhotoHotKeyContent:SetHotKeyPaths("Hud/Snapshot")'
    need(base_source.count(old_display) == 1, "QuickPhoto display source is missing or ambiguous.")
    base_source = base_source.replace(old_display, new_display, 1)
    old_button = '''\tfunction self.btnEnterPhotoUButton.luaClick()\n\t\tself:onClickPhotoBtn()\n\tend'''
    new_button = '''\tfunction self.btnEnterPhotoUButton.luaClick()\n\t\tself:openPhotoPanel()\n\tend'''
    need(base_source.count(old_button) == 1, "Photo-button source is missing or ambiguous.")
    base_source = base_source.replace(old_button, new_button, 1)
    _, original_button = _button_child(original, "onClickPhotoBtn")
    binding = original.named("bindBtnPhotoEvents")[2]
    names = base_methods(original)
    old_total = sum(_serialized(original.named(name)[2].raw) for name in names)
    old_total += _serialized(original_button.raw) + _serialized(binding.raw)

    def compile_at(padding):
        source = base_source
        replacements = _base_replacements(padding)
        for name in names:
            source = _replace_method(source, "BaseLDComponent", name, replacements[name])
        compiled = Chunk(compile_source(source, "@" + source_path.as_posix(), xlua_path))
        methods = {name: compiled.named(name)[2] for name in names}
        compiled_binding = compiled.named("bindBtnPhotoEvents")[2]
        _, button = _button_child(compiled, "openPhotoPanel")
        total = sum(_serialized(method.raw) for method in methods.values())
        total += _serialized(button.raw) + _serialized(compiled_binding.raw)
        return methods, button, compiled_binding, total

    padding = 0
    tested = set()
    for _ in range(12):
        if padding in tested or padding < 0:
            break
        tested.add(padding)
        methods, button, compiled_binding, new_total = compile_at(padding)
        delta = old_total - new_total
        if delta == 0:
            return methods, button, compiled_binding
        padding = max(0, padding + delta)
    for padding in range(max(0, padding - 8), padding + 9):
        if padding in tested:
            continue
        methods, button, compiled_binding, new_total = compile_at(padding)
        if new_total == old_total:
            return methods, button, compiled_binding
    raise ValueError("Could not balance persistent BaseLD method budget.")


def _compile_pets(source_root, xlua_path, padding=0):
    source_path = Path(source_root) / PETS_ENTRY
    source = source_path.read_text(encoding="utf-8")
    old = "self.checkExploreStateTimer = self:addRepeatTimer(1, function()"
    new = "self.checkExploreStateTimer = self:addRepeatTimer(0.05, function()"
    need(source.count(old) == 1, "Explore timer source is missing or ambiguous.")
    source = source.replace(old, new, 1)
    # ``p`` is a private local; its name length only changes the debug payload and is
    # the exact-size padding knob (cf. the BaseLD ``preset`` padding).
    p = "p" + "_" * padding
    source = _replace_method(source, "ClientPetsComponent", "checkCanExploreSwitch", f'''function ClientPetsComponent:checkCanExploreSwitch()\n\tlocal {p} = self._p\n\tif {p} then ClientUtils.safeDestroy({p}) end\n\tself._p = nil\n\tself._a = nil\n\tself:setModelVisible(127, true)\n\tself:setCurPetVisible(127, true)\nend''')
    source = _edit_method(source, "ClientPetsComponent", "checkAndResendExploreRequest", '''\n\tlocal p = self._p\n\tif p then\n\t\tself:setModelVisible(127, false)\n\t\tself:setCurPetVisible(127, false)\n\t\tp.eModel:SetTransformPosition(self.eModel:GetPositionAgentPosEx())\n\t\tp.eModel:SetTransformRotation(self.eModel:GetPositionAgentRotationEx())\n\t\tlocal a = self.isMoving\n\t\tif a ~= self._a then\n\t\t\tself._a = a\n\t\t\tlocal pc = require("Common.Const.PlayableConst")\n\t\t\tp:playAnimation(a and pc.RunLoop or pc.Idle)\n\t\tend\n\tend''')
    source = _edit_method(source, "ClientPetsComponent", "RPC_SC_OnControlToFollow", '''\n\tif self.isMainPlayer and (inputEvent == 5 or inputEvent == 7) then\n\t\tself:checkCanExploreSwitch()\n\t\tself._p = require("Utils.ClientVirtualEntityUtils").createPetVirtualEntityWithPetId(oldPetId, true)\n\t\tself:checkAndResendExploreRequest()\n\tend''')

    pattern = r"(function ClientPetsComponent:requestSwitchToPet\(clientSwitchReason, excludeStates\)\n\tif not self.isMainPlayer then\n\t\treturn false\n\tend)"
    addition = '''\n\n\tif self._p and clientSwitchReason == Const.CLIENT_SWITCH_REASON.ManualSwitch then\n\t\tself:checkCanExploreSwitch()\n\t\treturn true\n\tend'''
    source, count = re.subn(pattern, r"\1" + addition, source, count=1)
    need(count == 1, "requestSwitchToPet guard source is missing.")
    source = _edit_method(source, "ClientPetsComponent", "destroy", '''\n\tif self._p then self:checkCanExploreSwitch() end''')
    compiled = Chunk(compile_source(source, "@" + source_path.as_posix(), xlua_path))
    return {name: compiled.named(name)[2] for name in PETS_METHODS}


def _serialized(raw):
    return len(uleb(len(raw))) + len(raw)


PETS_MAX_PADDING = 512


def _balanced_pets_replacements(original, compile_at):
    """Find exact-size replacements: fewest stripped donors first, then smallest padding.

    ``compile_at(padding)`` returns the compiled replacement methods. Padding only grows the
    full (debug-carrying) form of ``checkCanExploreSwitch``, so it fills the gap left after
    stripping replacement and donor debug payloads.
    """
    donors = []
    for name in DONOR_METHODS:
        try:
            index = original.named(name)[1]
        except ValueError:
            continue
        method = original.functions[index]
        stripped = method.encode()
        if stripped != method.raw:
            donors.append((name, index, method.raw, stripped))
    cache = {}

    def choices_at(padding):
        if padding not in cache:
            compiled = compile_at(padding)
            cache[padding] = [(original.named(name)[1], method.raw, method.encode())
                              for name, method in compiled.items()]
        return cache[padding]

    old_total = sum(_serialized(original.functions[index].raw) for index, _, _ in choices_at(0))
    for donor_count in range(0, len(donors) + 1):
        for selected in itertools.combinations(donors, donor_count):
            donor_delta = sum(_serialized(s) - _serialized(r) for _, _, r, s in selected)
            if sum(_serialized(s) for _, _, s in choices_at(0)) + donor_delta > old_total:
                continue  # even fully stripped replacements overshoot; padding only adds
            for padding in range(PETS_MAX_PADDING + 1):
                choices = choices_at(padding)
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
    raise ValueError("Could not balance persistent ClientPetsComponent budget.")


def _base_patcher(methods, compiled_button, compiled_binding):
    def patch(data):
        chunk = Chunk(data)
        _, binding_index, binding = chunk.named("bindBtnPhotoEvents")
        if (SWITCH_ACTION in binding.keys and ORIGINAL_ACTION not in binding.keys and
                "Hud/Snapshot" in binding.keys and
                "createPetVirtualEntityWithPetId" in chunk.named("onClickPhotoBtn")[2].keys and
                any("openPhotoPanel" in child.keys and "phase" not in child.keys
                    for child in (chunk.functions[key[1]] for key in binding.keys
                                  if isinstance(key, tuple) and key[0] == "child"))):
            return data, "equal"
        button_index, _ = _button_child(chunk, "onClickPhotoBtn")
        replacements = {binding_index: compiled_binding.raw, button_index: compiled_button.raw}
        for name, method in methods.items():
            replacements[chunk.named(name)[1]] = method.raw
        result = _assemble(chunk, replacements)
        checked = Chunk(result)
        checked_binding = checked.named("bindBtnPhotoEvents")[2]
        need(SWITCH_ACTION in checked_binding.keys and ORIGINAL_ACTION not in checked_binding.keys and
             "Hud/Snapshot" in checked_binding.keys,
             "Persistent fallback/photo binding verification failed.")
        need("createPetVirtualEntityWithPetId" in checked.named("onClickPhotoBtn")[2].keys,
             "Persistent BaseLD verification failed.")
        _button_child(checked, "openPhotoPanel")
        return result, "patched"
    return patch


def _pets_patcher(compile_at):
    def patch(data):
        chunk = Chunk(data)
        if ("createPetVirtualEntityWithPetId" in chunk.named("RPC_SC_OnControlToFollow")[2].keys and
                "SetTransformPosition" in chunk.named("checkAndResendExploreRequest")[2].keys):
            return data, "equal"
        replacements = _balanced_pets_replacements(chunk, compile_at)
        result = _assemble(chunk, replacements)
        checked = Chunk(result)
        need("createPetVirtualEntityWithPetId" in checked.named("RPC_SC_OnControlToFollow")[2].keys,
             "Cutscene proxy creation verification failed.")
        need("SetTransformPosition" in checked.named("checkAndResendExploreRequest")[2].keys,
             "Persistent proxy update verification failed.")
        need(chunk.named("requestSwitchToPlayer")[2].raw == checked.named("requestSwitchToPlayer")[2].raw,
             "Server-authoritative untwine request changed.")
        return result, "patched"
    return patch


def transform(archive, index, source_root=None, xlua_path=None):
    need(source_root is not None and xlua_path is not None,
         "Cutscene persistence probe requires source and xLua paths.")
    meta = read_json(index)
    need(meta.get("CMDataMD5") == md5(archive) and meta.get("CMDataLen") == len(archive),
         "Archive/index mismatch.")
    with zipfile.ZipFile(io.BytesIO(archive)) as package:
        originals = {entry: package.read(entry) for entry in ENTRIES}
    base_chunk = Chunk(originals[BASE_ENTRY])
    pets_chunk = Chunk(originals[PETS_ENTRY])
    base_binding = base_chunk.named("bindBtnPhotoEvents")[2]
    base_equal = (SWITCH_ACTION in base_binding.keys and ORIGINAL_ACTION not in base_binding.keys and
                  "Hud/Snapshot" in base_binding.keys and
                  "createPetVirtualEntityWithPetId" in base_chunk.named("onClickPhotoBtn")[2].keys)
    pets_equal = ("createPetVirtualEntityWithPetId" in pets_chunk.named("RPC_SC_OnControlToFollow")[2].keys and
                  "SetTransformPosition" in pets_chunk.named("checkAndResendExploreRequest")[2].keys)
    detail = {"mode": "cutscene-visual-persistence-probe", "entries": list(ENTRIES),
              "build": meta.get("CMVersion")}
    if base_equal and pets_equal:
        return archive, index, {"state": "equal", **detail}
    need(not base_equal and not pets_equal, "Partial cutscene persistence probe detected.")
    base_methods, base_button, base_binding_method = _compile_base(source_root, xlua_path, base_chunk)
    patchers = {BASE_ENTRY: _base_patcher(base_methods, base_button, base_binding_method),
                PETS_ENTRY: _pets_patcher(lambda padding: _compile_pets(source_root, xlua_path, padding))}
    patched, states = {}, {}
    for entry in ENTRIES:
        patched[entry], states[entry] = patchers[entry](originals[entry])
    detail = {"mode": "cutscene-visual-persistence-probe", "entries": list(ENTRIES),
              "build": meta.get("CMVersion")}
    if all(state == "equal" for state in states.values()):
        return archive, index, {"state": "equal", **detail}
    need(all(state == "patched" for state in states.values()), "Partial cutscene persistence probe detected.")
    new_archive, working_index = archive, index
    for entry in ENTRIES:
        new_archive, working_index = replace_entry(new_archive, working_index, patched[entry], entry)
    need(len(new_archive) == len(archive), "Cutscene persistence probe changed archive size.")
    new_index = index
    pairs = [(md5(archive), md5(new_archive))]
    pairs.extend((md5(originals[entry]), md5(patched[entry])) for entry in ENTRIES)
    for before, after in pairs:
        old_hash, new_hash = before.encode(), after.encode()
        need(new_index.count(old_hash) == 1, "Cutscene-persistence hash is not unique.")
        new_index = new_index.replace(old_hash, new_hash, 1)
    need(len(new_index) == len(index), "Cutscene persistence probe changed index size.")
    need(read_json(new_index).get("CMDataMD5") == md5(new_archive),
         "Cutscene-persistence archive hash was not updated.")
    return new_archive, new_index, {"state": "patched", **detail}


def main():
    parser = argparse.ArgumentParser(description="Aniimo cutscene visual-persistence probe")
    parser.add_argument("action", choices=("check", "install", "restore"))
    parser.add_argument("--game-dir", required=True, type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    import installer
    installer.VERSION = "0.4.7-cutscene-photo-persistence-probe"
    installer.STATE = ".aniimo-client-tweaks-cutscene-visual-persistence-probe"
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
