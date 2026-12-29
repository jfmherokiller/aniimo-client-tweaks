"""Compile the pure-client visual-twining patch against audited sources."""
import hashlib
import re
from pathlib import Path

from bytecode_edit import Chunk
from luajit_compile import compile_source
from source_patch import ENTRIES, patch_source_texts


class ClientOnlyPatchError(RuntimeError):
    pass


def _signature(function):
    return function.flags, function.params, function.frame, function.uv, function.keys, function.code


def _chunk_name(source, entry):
    match = re.match(r"-- chunkname: (.+)", source)
    return match.group(1) if match else "@" + entry


def _is_patched(entries):
    try:
        pets = Chunk(entries[ENTRIES[0]])
        pets.named("isRestrictedLocalTwining")
        pets.named("shouldUseRestrictedLocalTwining")
        pets.named("canEnterRestrictedLocalTwining")
        pets.named("exitRestrictedLocalTwining")
        enter_keys = pets.named("enterRestrictedLocalTwining")[2].keys
        if ("ARK_STATE_NAME" not in enter_keys
                or "CT_BE_CONTROL_PET" not in enter_keys
                or "[ACT-DIAG] enter:start" not in enter_keys):
            return False
        for entry in ENTRIES[1:]:
            chunk = Chunk(entries[entry])
            switch_keys = chunk.named("switchControlPet")[2].keys
            shape_keys = chunk.named("shapeShifting")[2].keys
            binding_keys = chunk.named("setKeyBinding")[2].keys
            if ("shouldUseRestrictedLocalTwining" not in switch_keys
                    or "shouldUseRestrictedLocalTwining" not in shape_keys
                    or "canEnterRestrictedLocalTwining" not in shape_keys
                    or "[ACT-DIAG] shape" not in " ".join(str(key) for key in shape_keys)
                    or "Bind/SwitchPet" not in binding_keys
                    or "enterRestrictedLocalTwining" not in switch_keys
                    or "exitRestrictedLocalTwining" not in switch_keys):
                return False
        return True
    except Exception:
        return False


def _validate_source_baseline(originals, sources, xlua_path):
    for entry in ENTRIES:
        installed = Chunk(originals[entry])
        compiled = Chunk(compile_source(sources[entry], _chunk_name(sources[entry], entry), xlua_path))
        if len(installed.functions) != len(compiled.functions):
            raise ClientOnlyPatchError(f"Source prototype count does not match installed {entry}")
        for index, (left, right) in enumerate(zip(installed.functions, compiled.functions)):
            if _signature(left) != _signature(right):
                raise ClientOnlyPatchError(f"Source semantics do not match installed {entry} prototype {index}")


def _validate_local_helpers(patched):
    pets = Chunk(patched[ENTRIES[0]])
    for method in ("isRestrictedLocalTwining", "shouldUseRestrictedLocalTwining", "canEnterRestrictedLocalTwining", "enterRestrictedLocalTwining", "exitRestrictedLocalTwining"):
        function = pets.named(method)[2]
        for key in function.keys:
            if isinstance(key, str) and (key == "serverMsg" or key == "controlEntity" or key.startswith("RPC_")):
                raise ClientOnlyPatchError(f"Network/control operation leaked into {method}: {key}")


def build_entries(originals, source_root, xlua_path):
    if set(originals) != set(ENTRIES):
        raise ClientOnlyPatchError("Expected exactly the three installed twining entries")
    if _is_patched(originals):
        hashes = {entry: hashlib.sha256(originals[entry]).hexdigest() for entry in ENTRIES}
        return dict(originals), {
            "state": "equal",
            "entries": list(ENTRIES),
            "after": hashes,
            "mode": "visual-proxy",
            "server_control_state": "unchanged",
        }

    source_root = Path(source_root)
    sources = {}
    for entry in ENTRIES:
        path = source_root / entry
        if not path.is_file():
            raise ClientOnlyPatchError(f"Audited source is missing: {path}")
        sources[entry] = path.read_text(encoding="utf-8-sig")

    _validate_source_baseline(originals, sources, xlua_path)
    patched_sources, _ = patch_source_texts(sources)
    patched = {
        entry: compile_source(source, _chunk_name(source, entry), xlua_path)
        for entry, source in patched_sources.items()
    }
    _validate_local_helpers(patched)

    details = {
        "state": "patched",
        "entries": list(ENTRIES),
        "before": {entry: hashlib.sha256(originals[entry]).hexdigest() for entry in ENTRIES},
        "after": {entry: hashlib.sha256(patched[entry]).hexdigest() for entry in ENTRIES},
        "mode": "visual-proxy",
        "server_control_state": "unchanged",
    }
    return patched, details
