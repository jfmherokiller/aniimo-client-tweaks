"""Regenerate the installer's embedded APD patches for the live Aniimo build.

Developer-only. Run under a *Windows* Python (natively or via wine) because compilation
uses the game's own xlua.dll through ctypes.WinDLL:

    python dev/decompile_targets.py              # any Python; writes docs/decompiled/<build>
    wine python.exe dev/generate_build.py        # writes InstallerPort/patches/*-<build>.apd

Live resources must be synchronized stock files of the build. Before anything is written,
the unmodified decompiled source is recompiled and every prototype the mod transplants is
compared with the shipped bytecode (instructions, upvalues, constants). A mismatch means
the decompile is not a faithful base for compiling replacements, and generation stops.
"""
import hashlib
import importlib.util
import io
import json
import pathlib
import struct
import sys
import zipfile

MOD = pathlib.Path(__file__).resolve().parents[1]
ROOT = MOD.parents[2]
REFERENCE = ROOT / "modding/reference/Uniform-Mouse-Sensitivity-2026-09-25/Aniimo-Camera-Axis-Fix-1.1.0/app"
sys.path.insert(0, str(REFERENCE))
_spec = importlib.util.spec_from_file_location("camera_archive_patch", REFERENCE / "archive_patch.py")
camera_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(camera_module)
sys.path.insert(0, str(MOD / "app"))
import cutscene_visual_persistence_probe as probe  # noqa: E402
import speedstam_patch as speedmod  # noqa: E402
import skillspam_patch as skillmod  # noqa: E402
from bytecode_edit import Chunk  # noqa: E402
from luajit_compile import compile_source  # noqa: E402

XLUA = ROOT / "Aniimo_Data/Plugins/x86_64/xlua.dll"
OUT = MOD / "InstallerPort/patches"
FIXTURES = MOD / "tests/InstallerPort.Tests/fixtures"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def make_patch(before, after):
    assert len(before) == len(after)
    spans, i = [], 0
    while i < len(before):
        if before[i] == after[i]:
            i += 1
            continue
        start = i
        while i < len(before) and before[i] != after[i]:
            i += 1
        spans.append((start, before[start:i], after[start:i]))
    head = (b"APD1" + struct.pack("<q", len(before)) + hashlib.sha256(before).digest() +
            hashlib.sha256(after).digest() + struct.pack("<i", len(spans)))
    return head + b"".join(struct.pack("<qi", off, len(a)) + a + b for off, a, b in spans), len(spans)


def transplanted(chunk, base):
    """Map label -> prototype for every original function the patch replaces or keeps-checked."""
    if base:
        found = {name: chunk.named(name)[2] for name in probe.base_methods(chunk)}
        found["bindBtnPhotoEvents"] = chunk.named("bindBtnPhotoEvents")[2]
        found["openPhotoPanel"] = chunk.named("openPhotoPanel")[2]
        found["luaClick"] = probe._button_child(chunk, "onClickPhotoBtn")[1]
        return found
    names = probe.PETS_METHODS + ("requestSwitchToPlayer",)
    return {name: chunk.named(name)[2] for name in names}


REPLACED = {"onClickPhotoBtn", "refreshPhotoBtnState", "onDestroy", "checkCanExploreSwitch"}


def check_fidelity(source_root, originals):
    """Prove the decompiled source is a faithful compile base.

    Functions whose original body is kept (edited in place or checked unchanged) must
    recompile to identical instructions/upvalues/constants. Wholesale-replaced methods
    only need the module's local-slot layout to be right, which is proven by every
    prototype in the chunk having identical upvalue descriptors.
    """
    for entry, base in ((probe.BASE_ENTRY, True), (probe.PETS_ENTRY, False)):
        path = source_root / entry
        compiled = Chunk(compile_source(path.read_text(encoding="utf-8"), "@" + path.as_posix(), XLUA))
        shipped = Chunk(originals[entry])
        assert len(compiled.functions) == len(shipped.functions), (entry, "prototype count")
        # Upvalue *order* is first-use order and shifts when the decompiler rewrites
        # `a > b` as `b < a`; the captured slot set is what proves the local layout.
        uv_bad = [i for i, (a, b) in enumerate(zip(compiled.functions, shipped.functions))
                  if sorted(a.uv) != sorted(b.uv)]
        assert not uv_bad, f"decompiled {entry} upvalue layout differs at prototypes {uv_bad[:20]}"
        ours, theirs = transplanted(compiled, base), transplanted(shipped, base)
        bad = [name for name in theirs
               if name not in REPLACED and ours[name].encode() != theirs[name].encode()]
        assert not bad, f"decompiled {entry} does not reproduce shipped bytecode for {bad}"
        same = sum(a.encode() == b.encode() for a, b in zip(compiled.functions, shipped.functions))
        print("fidelity ok", entry.rsplit("/", 1)[-1], f"{same}/{len(shipped.functions)} identical,",
              "all upvalue layouts identical; kept:", sorted(set(theirs) - REPLACED))


def check_speedstam_fidelity(source_root, originals):
    """Prove the speedstam entries recompile to their shipped methods.

    ClientStaminaComponent carries three functions whose decompiled text is
    known-lossy (ctor/queryStaminaConfig/checkFullStamina); none are recompiled
    by the patch -- donors are raw-swapped from the shipped chunk -- so the
    fidelity bar is the upvalue layout of every prototype plus exact
    recompilation of the two edited methods.
    """
    for entry, name in ((speedmod.STAMINA_ENTRY, "costStamina"),
                        (speedmod.ATTRIBUTE_ENTRY, "getRawSpeed")):
        path = source_root / entry
        compiled = Chunk(compile_source(path.read_text(encoding="utf-8"),
                                        "@" + path.as_posix(), XLUA))
        shipped = Chunk(originals[entry])
        assert len(compiled.functions) == len(shipped.functions), (entry, "prototype count")
        uv_bad = [i for i, (a, b) in enumerate(zip(compiled.functions, shipped.functions))
                  if sorted(a.uv) != sorted(b.uv)]
        assert not uv_bad, f"decompiled {entry} upvalue layout differs at prototypes {uv_bad[:20]}"
        assert compiled.named(name)[2].encode() == shipped.named(name)[2].encode(), \
            f"decompiled {entry} {name} is not faithful"
        print("speedstam fidelity ok", entry.rsplit("/", 1)[-1], name,
              "exact; all upvalue layouts identical")


def check_skillspam_fidelity(source_root, originals):
    """Prove the AbilityComponent cast gates recompile to their shipped methods.

    AbilityComponent is large and its decompiled text is partially lossy; the
    skillspam patch recompiles only the two cast gates, so the fidelity bar is
    exact recompilation of those methods plus an identical upvalue layout for
    every prototype (donors are raw-swapped from the shipped chunk).
    """
    entry = skillmod.ENTRY
    path = source_root / entry
    compiled = Chunk(compile_source(path.read_text(encoding="utf-8"),
                                    "@" + path.as_posix(), XLUA))
    shipped = Chunk(originals[entry])
    assert len(compiled.functions) == len(shipped.functions), (entry, "prototype count")
    uv_bad = [i for i, (a, b) in enumerate(zip(compiled.functions, shipped.functions))
              if sorted(a.uv) != sorted(b.uv)]
    assert not uv_bad, f"decompiled {entry} upvalue layout differs at prototypes {uv_bad[:20]}"
    for name in skillmod.EDITED:
        assert compiled.named(name)[2].encode() == shipped.named(name)[2].encode(), \
            f"decompiled {entry} {name} is not faithful"
        print("skillspam fidelity ok", entry.rsplit("/", 1)[-1], name,
              "exact; all upvalue layouts identical")


def main():
    base = ROOT / "Aniimo_Data/StreamingAssets/cvs/res/lua"
    other = ROOT / "Aniimo_Data/cvs/res/lua"
    stock_archive, stock_index = (base / "LuaScripts.xdf").read_bytes(), (base / "LuaScripts.xdt").read_bytes()
    assert stock_archive == (other / "LuaScripts.xdf").read_bytes(), "resource copies differ"
    assert stock_index == (other / "LuaScripts.xdt").read_bytes(), "resource copies differ"
    build = json.loads(stock_index)["CMVersion"]
    source_root = ROOT / f"modding/docs/decompiled/{build}"
    assert source_root.is_dir(), f"run dev/decompile_targets.py first ({source_root})"
    with zipfile.ZipFile(io.BytesIO(stock_archive)) as package:
        originals = {entry: package.read(entry) for entry in probe.ENTRIES}
        speed_originals = {entry: package.read(entry) for entry in speedmod.ENTRIES}
        skill_originals = {entry: package.read(entry) for entry in skillmod.ENTRIES}
    check_fidelity(source_root, originals)
    check_speedstam_fidelity(source_root, speed_originals)
    check_skillspam_fidelity(source_root, skill_originals)

    camera_archive, camera_index, detail = camera_module.transform(stock_archive, stock_index)
    assert detail["state"] == "original" and detail["build"] == build and camera_archive != stock_archive, detail
    FIXTURES.mkdir(parents=True, exist_ok=True)
    for ext, before, after in (("xdf", stock_archive, camera_archive), ("xdt", stock_index, camera_index)):
        (FIXTURES / f"camera-axis-{build}.{ext}.apd").write_bytes(make_patch(before, after)[0])
    print("build", build, "stock", sha(stock_archive), sha(stock_index))
    print("camera", sha(camera_archive), sha(camera_index))

    FEATURES = {"speedstam": speedmod, "skillspam": skillmod}
    COMBOS = [("", ()), ("-speedstam", ("speedstam",)), ("-skillspam", ("skillspam",)),
              ("-full", ("speedstam", "skillspam"))]
    for bname, (base_archive, base_index) in {
            "stock": (stock_archive, stock_index),
            "camera": (camera_archive, camera_index)}.items():
        for suffix, combo in COMBOS:
            flavor = f"{bname}-{build}{suffix}"
            changed_archive, changed_index, detail = probe.transform(base_archive, base_index,
                                                                     source_root, XLUA)
            assert detail["state"] == "patched" and detail["build"] == build, detail
            again = probe.transform(changed_archive, changed_index, source_root, XLUA)
            assert again[2]["state"] == "equal" and again[0] == changed_archive, "not idempotent"
            applied = set(probe.ENTRIES)
            for feature in combo:
                module = FEATURES[feature]
                feat_archive, feat_index, feat_detail = module.transform(
                    changed_archive, changed_index, source_root, XLUA)
                assert feat_detail["state"] == "patched" and feat_detail["build"] == build, feat_detail
                feat_again = module.transform(feat_archive, feat_index, source_root, XLUA)
                assert feat_again[2]["state"] == "equal" and feat_again[0] == feat_archive, \
                    feature + " not idempotent"
                changed_archive, changed_index = feat_archive, feat_index
                applied.update(module.ENTRIES)
            with zipfile.ZipFile(io.BytesIO(base_archive)) as original, \
                    zipfile.ZipFile(io.BytesIO(changed_archive)) as changed:
                assert original.namelist() == changed.namelist()
                assert original.testzip() is None and changed.testzip() is None
                for info in original.infolist():
                    assert info.header_offset == changed.getinfo(info.filename).header_offset
                    assert info.file_size == changed.getinfo(info.filename).file_size
                    if info.filename not in applied:
                        assert original.read(info.filename) == changed.read(info.filename)
                old_base, new_base = Chunk(original.read(probe.BASE_ENTRY)), Chunk(changed.read(probe.BASE_ENTRY))
                old_pets, new_pets = Chunk(original.read(probe.PETS_ENTRY)), Chunk(changed.read(probe.PETS_ENTRY))
                assert old_base.named("openPhotoPanel")[2].raw == new_base.named("openPhotoPanel")[2].raw
                assert old_pets.named("requestSwitchToPlayer")[2].raw == new_pets.named("requestSwitchToPlayer")[2].raw
                assert len(old_base.functions) == len(new_base.functions)
                assert len(old_pets.functions) == len(new_pets.functions)
                binding = new_base.named("bindBtnPhotoEvents")[2].keys
                assert "Hud/SwitchPet" in binding and "Hud/Snapshot" in binding and "Hud/QuickPhoto" not in binding
                for name in probe.base_methods(new_base):
                    keys = [k for k in new_base.named(name)[2].keys if isinstance(k, str)]
                    assert not any(k.startswith("RPC_") or k in probe.FORBIDDEN for k in keys), (name, keys)
                for name in probe.PETS_METHODS:
                    if name == "requestSwitchToPet":
                        continue  # the original method body legitimately sends the normal RPC
                    keys = [k for k in new_pets.named(name)[2].keys if isinstance(k, str)]
                    added = set(keys) - {k for k in old_pets.named(name)[2].keys if isinstance(k, str)}
                    assert not any(k.startswith("RPC_") or k in probe.FORBIDDEN for k in added), (name, added)
                if "speedstam" in combo:
                    old_stam = Chunk(original.read(speedmod.STAMINA_ENTRY))
                    new_stam = Chunk(changed.read(speedmod.STAMINA_ENTRY))
                    old_attr = Chunk(original.read(speedmod.ATTRIBUTE_ENTRY))
                    new_attr = Chunk(changed.read(speedmod.ATTRIBUTE_ENTRY))
                    new_cost = new_stam.named("costStamina")[2]
                    assert speedmod.STAMINA_MARKER.encode() in new_cost.raw
                    new_speed = new_attr.named("getRawSpeed")[2]
                    assert all(marker in new_speed.keys for marker in speedmod.ATTRIBUTE_MARKERS)
                    assert len(old_stam.functions) == len(new_stam.functions)
                    assert len(old_attr.functions) == len(new_attr.functions)
                    for method in (new_cost, new_speed):
                        keys = [k for k in method.keys if isinstance(k, str)]
                        assert not any(k.startswith("RPC_") or k in probe.FORBIDDEN for k in keys), keys
                if "skillspam" in combo:
                    old_abil = Chunk(original.read(skillmod.ENTRY))
                    new_abil = Chunk(changed.read(skillmod.ENTRY))
                    new_cd = new_abil.named("checkAbilityCd")[2]
                    new_cost_gate = new_abil.named("checkAbilityCost")[2]
                    assert skillmod.NOCD_MARKER.encode() in new_cd.raw
                    assert skillmod.NOCOST_MARKER.encode() in new_cost_gate.raw
                    assert len(old_abil.functions) == len(new_abil.functions)
                    for method in (new_cd, new_cost_gate):
                        keys = [k for k in method.keys if isinstance(k, str)]
                        assert not any(k.startswith("RPC_") or k in probe.FORBIDDEN for k in keys), keys
            for ext, before, after in (("xdf", base_archive, changed_archive),
                                       ("xdt", base_index, changed_index)):
                patch, count = make_patch(before, after)
                path = OUT / f"{flavor}.{ext}.apd"
                path.write_bytes(patch)
                print(path.name, "bytes", len(patch), "spans", count,
                      "before", sha(before), "after", sha(after))


if __name__ == "__main__":
    main()
