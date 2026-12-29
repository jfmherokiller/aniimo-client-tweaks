import json
import shutil
from pathlib import Path


def baseline_file(game_root, relative):
    game_root = Path(game_root)
    for state_name in (
        ".aniimo-client-tweaks-cutscene-visual-persistence-probe",
        ".aniimo-client-tweaks-ark-virtual-proxy-probe",
        ".aniimo-client-tweaks-ark-pet-follow-probe",
        ".aniimo-client-tweaks-ark-local-hide-probe",
        ".aniimo-client-tweaks-ark-photo-probe",
        ".aniimo-client-tweaks-hpui-raw-model-probe",
        ".aniimo-client-tweaks-hpui-model-probe",
        ".aniimo-client-tweaks-hpui-hide-probe",
        ".aniimo-client-tweaks-hpui-probe",
        ".aniimo-client-tweaks-effect-probe",
        ".aniimo-client-tweaks-visual-probe",
        ".aniimo-client-tweaks-input-probe",
        ".aniimo-client-tweaks",
    ):
        active = game_root / state_name / "active.json"
        if not active.is_file():
            continue
        document = json.loads(active.read_text(encoding="utf-8"))
        if document.get("status") != "installed":
            continue
        relative_posix = Path(relative).as_posix()
        if not any(record.get("relative") == relative_posix for record in document.get("files", [])):
            continue
        backup = game_root / state_name / "backups" / document["generation"] / relative_posix
        if backup.is_file():
            return backup
    return game_root / relative


def copy_baseline_game(game_root, target, entries):
    game_root = Path(game_root)
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    shutil.copy2(game_root / "Aniimo.exe", target / "Aniimo.exe")

    lua_target = target / "Aniimo_Data/StreamingAssets/cvs/res/lua"
    lua_target.mkdir(parents=True, exist_ok=True)
    for name in ("LuaScripts.xdf", "LuaScripts.xdt"):
        relative = f"Aniimo_Data/StreamingAssets/cvs/res/lua/{name}"
        shutil.copy2(baseline_file(game_root, relative), lua_target / name)

    source_root = game_root / "modding/tools/Aniimor/client"
    target_root = target / "modding/tools/Aniimor/client"
    for entry in entries:
        destination = target_root / entry
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_root / entry, destination)

    xlua_target = target / "Aniimo_Data/Plugins/x86_64/xlua.dll"
    xlua_target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(game_root / "Aniimo_Data/Plugins/x86_64/xlua.dll", xlua_target)
    return target
