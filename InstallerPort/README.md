# Aniimo Client Tweaks 0.6.0 — standalone installer

This is a **single executable**, one for Windows and one for Linux (Steam/Proton). Users do not need Python, .NET, Aniimor, or xLua tools. The in-game mod still uses Aniimo's Lua runtime; this C# program only applies and reverses a verified, exact-size offline patch. It does not inject a DLL or load BepInEx.

## Install / uninstall

1. Close Aniimo normally. Do not run the installer while the game is open.
2. Put `AniimoClientTweaksInstaller.exe` in the folder containing `Aniimo.exe` and double-click it.
3. Choose **1** to install (or adopt an existing, verified Python 0.4.7 installation). Choose **2** to uninstall, **3** to check, or Enter to quit.
4. Leave `.aniimo-client-tweaks-standalone` in the game folder: it contains the verified backups needed to uninstall. Do not delete it while the mod is installed.

**Linux (Steam/Proton):** extract the Linux zip anywhere, then run `./AniimoClientTweaksInstaller` in a terminal (`chmod +x` it first if your extractor dropped the permission). It finds the game through Steam's library list (native or Flatpak Steam); if it can't, it asks for the folder, or pass `--game-dir`. Close the game in Steam first: the installer refuses while any `Aniimo.exe` process (Proton) is running.

Alternatively, run `AniimoClientTweaksInstaller.exe check|install|uninstall --game-dir "<Aniimo game folder>" --json` from a terminal. If the executable is not in the game folder, the interactive mode asks for its path.

The installer supports verified resource builds **3714366**, **3746914**, **3880756**, and **4263658**, with either stock Lua resources or Camera Axis Fix 1.1.0 already applied to that same build. Both resource copies must have the same supported baseline. An Aniimo update can remove both modifications; the installer does **not** reapply Camera Axis Fix to stock files. If it says `unsupported`, do not force it: update the mod for that game build, or launch Aniimo once to let it synchronize resource copies and then check again. It refuses partial modifications, unknown files, missing backups, and a running game.

If a game update replaced a previous installation with clean files of a supported build, `check` reports `superseded`. Install (or uninstall) then moves the stale journal and its old-build backups to `.aniimo-client-tweaks-standalone/superseded/<time>/` — nothing is deleted — and proceeds against the new build. This only happens when **no** game file matches the old install's before/after hashes and **every** file exactly matches a supported clean baseline; anything else stays `recovery_required`.

An existing Python-installed 0.4.7 build appears as `external_install` before adoption. With Aniimo closed, choose **Install** to verify and copy its original backups into the C# install journal; then this executable can uninstall it. Other mod versions are not adopted.

This remains a **client-only cosmetic proxy** in restricted areas, not actual server-side pet control. Aniimo's original authoritative twining remains in unrestricted areas. Native integrity or telemetry checks have not been ruled out; no claim of undetectability is made.

**0.6.0 adds speedstam:** infinite stamina and double movement speed, bundled into the same exact-size resource patch (build 4263658). `ClientStaminaComponent.costStamina` returns before spending (`if true then return end`), and `ActorCombatAttribute.getRawSpeed` doubles the returned value only when `self.entity == pg.me`, so pets and other actors keep stock speeds. Both edits are Lua-runtime changes in the same `LuaScripts` archive — no DLL injection, no new RPCs, no control-flow flags sent to the server. The doubled speed is still observable in position updates, so server-side rubber-banding or detection has not been ruled out; treat it as a client-side convenience.

Patches for a new game build are regenerated from synchronized **stock** resources (developer-only; needs the game's xlua.dll through a Windows Python, natively or under wine):

1. `python dev/decompile_targets.py` — decompiles the four target scripts of the live build (`BaseLDComponent`, `ClientPetsComponent`, `ClientStaminaComponent`, `ActorCombatAttribute`) into `modding/docs/decompiled/<build>/` (remapped opcodes + ljd, with ljd's dropped-`nil` output repaired). The game must be closed and its resource copies **stock**: a mod-installed game decompiles the patched bytecode instead.
2. `python dev/generate_build.py` — first recompiles the unmodified decompile and requires every kept/edited function to match the shipped bytecode exactly and every function's upvalue slots to match; only then builds `stock-<build>`/`camera-<build>` APDs (Camera Axis Fix applied in memory from `modding/reference/`), checking size/offsets, idempotence, untouched `openPhotoPanel`/`requestSwitchToPlayer`, and no new control/RPC symbols in the local-only code. It then applies the speedstam edits (`app/speedstam_patch.py`) with their own recompilation fidelity gate, and verifies the combined result: exact size, idempotent re-transform, no new control/RPC keys, and the speedstam bytecode markers present.

For 3880756, `ClientPetsComponent` grew (236 → 260 functions, vehicle code added), so it was rebuilt from a fresh decompile rather than the older Aniimor sources. The exact-size budget is met by the debug-name padding knob plus debug-info stripping of one unrelated donor function (`RPC_SC_OnPetChangeTemplate`; instructions unchanged). Full-size copy install/restore passes for both variants. For 4263658, `BaseLDComponent` was refactored and no longer defines `onDestroy` (it was only a same-behavior byte donor), so it is optional and the padding knob covers the budget. The speedstam edits fit the exact-size budget the same way (padding knob plus minimal donor stripping), verified by recompilation of `costStamina` and `getRawSpeed`. **In-game behavior on 3880756 and 4263658, and the speedstam effects on 4263658, have not yet been retested in-game.**

## Building from source

From the mod root, run `dotnet run --project tests/InstallerPort.Tests/InstallerPort.Tests.csproj` for integration checks and `dotnet publish InstallerPort/InstallerPort.csproj -c Release -r <win-x64|linux-x64> --self-contained true -p:PublishSingleFile=true -p:EnableCompressionInSingleFile=true -p:DebugType=none -o InstallerPort/dist/<rid>` to produce the standalone executable. The `.apd` resources contain only byte differences, not whole game archives. The Python code under `app/` remains developer reference/build tooling and is **not** required by the executable.
