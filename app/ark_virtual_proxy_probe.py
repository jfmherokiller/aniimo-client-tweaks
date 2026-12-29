"""Exact-size Astra local virtual-pet transformation probe."""
import argparse
import json
import re
import sys
from pathlib import Path

from ark_photo_probe import (BALANCED_ACTION, ENTRY, ORIGINAL_ACTION,
                             ORIGINAL_BALANCE, SWITCH_ACTION)
from bytecode_edit import Chunk
from hud_hide_probe import _assemble, _constant
from input_probe import transform_with_patcher
from luajit_base import need
from luajit_compile import compile_source

METHODS = ("onClickPhotoBtn", "openPhotoPanel", "refreshPhotoBtnState", "onDestroy")
EXPECTED_SIZES = {
    "onClickPhotoBtn": 445,
    "openPhotoPanel": 602,
    "refreshPhotoBtnState": 418,
    "onDestroy": 54,
}

REPLACEMENTS = {
    "onClickPhotoBtn": '''function BaseLDComponent:onClickPhotoBtn(preset12345_______________________________________________________, snapshot)
\tself:openPhotoPanel()
\tif self._p then
\t\tlocal me = pg.me
\t\tme:setModelVisible(127, false)
\t\tme:setCurPetVisible(127, false)
\t\tself:refreshPhotoBtnState()
\t\tself._t = require("Core.Timer.TimerManager").addRepeatTimer(0.05, require("Core.Common.CallbackHandler")(self, "refreshPhotoBtnState"))
\tend
end''',
    "openPhotoPanel": '''function BaseLDComponent:openPhotoPanel(destroy)
\tif self._p then
\t\tif self._t then require("Core.Timer.TimerManager").removeTimer(self._t) end
\t\trequire("Utils.ClientUtils").safeDestroy(self._p)
\t\tself._p = nil
\t\tself._t = nil
\t\tself._a = nil
\t\tlocal me = pg.me
\t\tme:setModelVisible(127, true)
\t\tme:setCurPetVisible(127, true)
\t\tif destroy then return HudBaseComponent.onDestroy(self) end
\t\treturn
\tend
\tif destroy then return HudBaseComponent.onDestroy(self) end
\tlocal pet = pg.me:getCurPetEntity()
\tif pet then self._p = require("Utils.ClientVirtualEntityUtils").createPetVirtualEntityWithPetId(pet.id, true) end
\treturn self._p
end''',
    "refreshPhotoBtnState": '''function BaseLDComponent:refreshPhotoBtnState()
\tlocal p = self._p
\tif not p then return end
\tlocal me = pg.me
\tp.eModel:SetTransformPosition(me.eModel:GetPositionAgentPosEx())
\tp.eModel:SetTransformRotation(me.eModel:GetPositionAgentRotationEx())
\tlocal a = me.isMoving
\tif a ~= self._a then
\t\tself._a = a
\t\tlocal pc = require("Common.Const.PlayableConst")
\t\tp:playAnimation(a and pc.RunLoop or pc.Idle)
\tend
end''',
    "onDestroy": '''function BaseLDComponent:onDestroy()
\treturn self:openPhotoPanel(true)
end''',
}


def _replace_method(source, name, replacement):
    suffix = r"(?=\n\nreturn BaseLDComponent)" if name == "onDestroy" else r"(?=\n\nfunction BaseLDComponent:)"
    pattern = rf"function BaseLDComponent:{name}\b.*?\nend{suffix}"
    result, count = re.subn(pattern, replacement, source, count=1, flags=re.S)
    need(count == 1, name + " source method is missing or ambiguous.")
    return result


def _compiled_methods(source_root, xlua_path):
    source_path = Path(source_root) / ENTRY
    source = source_path.read_text(encoding="utf-8")
    for name in METHODS:
        source = _replace_method(source, name, REPLACEMENTS[name])
    compiled = Chunk(compile_source(source, "@" + source_path.as_posix(), xlua_path))
    methods = {name: compiled.named(name)[2] for name in METHODS}
    need({name: len(method.raw) for name, method in methods.items()} == EXPECTED_SIZES,
         "Compiled virtual-proxy method sizes changed.")
    forbidden = ("RPC_", "serverMsg", "sendSwitchControlRequest", "switchToPet",
                 "switchControl", "controlEntity", "followEntity", "refreshFollowState")
    for method in methods.values():
        need(not any(token in str(key) for key in method.keys for token in forbidden),
             "Virtual-proxy method contains a forbidden symbol.")
    return methods


def _patcher(methods):
    def patch_script(data):
        chunk = Chunk(data)
        _, binding_index, binding = chunk.named("bindBtnPhotoEvents")
        current = {name: chunk.named(name) for name in METHODS}
        if (SWITCH_ACTION in binding.keys and "createPetVirtualEntityWithPetId" in
                current["openPhotoPanel"][2].keys):
            return data, "equal"

        binding_raw = binding.raw
        for old, new in ((ORIGINAL_ACTION, SWITCH_ACTION),
                         (ORIGINAL_BALANCE, BALANCED_ACTION)):
            old_constant, new_constant = _constant(old), _constant(new)
            need(binding_raw.count(old_constant) == 1,
                 old + " binding is missing or ambiguous.")
            binding_raw = binding_raw.replace(old_constant, new_constant, 1)
        need(len(binding_raw) == len(binding.raw), "Fallback binding size changed.")

        replacements = {binding_index: binding_raw}
        old_total = 0
        new_total = 0
        for name in METHODS:
            _, index, old_method = current[name]
            replacements[index] = methods[name].raw
            old_total += len(old_method.raw)
            new_total += len(methods[name].raw)
        need(old_total == new_total, "Virtual-proxy method budget changed.")

        result = _assemble(chunk, replacements)
        checked = Chunk(result)
        need(SWITCH_ACTION in checked.named("bindBtnPhotoEvents")[2].keys,
             "Virtual-proxy fallback binding verification failed.")
        need("createPetVirtualEntityWithPetId" in checked.named("openPhotoPanel")[2].keys,
             "Virtual-proxy creation verification failed.")
        return result, "patched"
    return patch_script


def transform(archive, index, source_root=None, xlua_path=None):
    need(source_root is not None and xlua_path is not None,
         "Virtual-proxy probe requires source and xLua paths.")
    methods = _compiled_methods(source_root, xlua_path)
    return transform_with_patcher(
        archive, index, _patcher(methods), "ark-virtual-proxy-probe", (ENTRY,)
    )


def main():
    parser = argparse.ArgumentParser(description="Aniimo Astra local virtual-pet probe")
    parser.add_argument("action", choices=("check", "install", "restore"))
    parser.add_argument("--game-dir", required=True, type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    import installer
    installer.VERSION = "0.4.5-ark-virtual-proxy-probe"
    installer.STATE = ".aniimo-client-tweaks-ark-virtual-proxy-probe"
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
