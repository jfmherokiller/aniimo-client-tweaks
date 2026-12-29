# Aniimo Client Tweaks

Client-side tweaks for **Aniimo** (Steam app 4126040).

**Restricted-area twining, local only.** Where the game allows twining, pressing **C** runs the original, unchanged path: the server request, its confirmation, and the normal controller. Where twining is restricted, **C** shows a *cosmetic* copy of your current pet that follows and animates over your character. Nothing is sent to the server: you stay the controlled, server-authoritative player. Dialogue and cutscene untwining still runs normally, and the cosmetic pet comes back afterwards until you press **C** again.

**Photo controls preserved.** The HUD photo button opens photo mode, and **8** (Snapshot) takes a screenshot, separate from **C**.

## Install

Download the zip for your platform from [Releases](../../releases). No Python or .NET install is needed.

**Windows:** extract it, put `AniimoClientTweaksInstaller.exe` in the folder containing `Aniimo.exe`, close the game, and double-click it. Choose **1** to install, **2** to uninstall, or **3** to check.

**Linux (Steam/Proton):** extract it anywhere and run `./AniimoClientTweaksInstaller` in a terminal. It finds the game through Steam's library list (native or Flatpak Steam). If it can't, it asks for the folder, or you can pass `--game-dir`. Close the game first.

Scripted use: `AniimoClientTweaksInstaller check|install|uninstall [--game-dir <Aniimo folder>] [--json]`.

Supported game resource builds: **3714366, 3746914, 3880756, 4263658**, each with either stock Lua resources or [Camera Axis Fix](#credits) 1.1.0 already applied. The installer:

- refuses unknown, mixed, or partially modified files, and refuses to run while the game is running;
- backs up the original files to `.aniimo-client-tweaks-standalone` in the game folder before writing, and verifies every write by reading it back;
- restores the exact original bytes on uninstall.

Don't delete that folder while the mod is installed. After a game update, the game's own files replace the mod. If the installer reports `unsupported`, the mod hasn't been updated for that build yet. If it reports `superseded`, it can safely install over the leftover record from the previous build.

## Limitations

- The pet shown in restricted areas is purely visual. Movement, collision, interaction, combat, skills, and stamina all stay your character's.
- The mod changes local Lua archives. No claim is made that native integrity checks, anti-cheat, or telemetry cannot detect modified files.
- Version 0.1.0 was withdrawn because it still sent the normal control request; see `WITHDRAWN_0.1.0.md`.

## How it works

Aniimo ships its Lua scripts as LuaJIT bytecode with remapped opcodes, packed into `LuaScripts.xdf` with a hash index, `LuaScripts.xdt`. Two copies exist: `StreamingAssets` and the runtime cache, which the game syncs on launch. The patch replaces a handful of methods in `BaseLDComponent` (HUD photo/C bindings) and `ClientPetsComponent` (cosmetic proxy lifecycle and animation). It is **exact-size**: every patched script, archive offset, and the index keep their original lengths, which is the only edit shape proven to load reliably. Replacement methods are compiled with the game's own `xlua.dll`, and size differences are balanced by trimming or padding only debug-name metadata.

The installer (`InstallerPort/`, C# .NET 8, published as self-contained single files) embeds per-build **APD** patches. Each holds only changed-byte spans plus SHA-256 hashes of the input and output, never whole game archives.

## Development

Layout expected by the developer tooling: this repository checked out at `<Aniimo>/modding/modcode/AniimoClientTweaks`, with [Aniimor](https://github.com/arrietybeu/Aniimor) at `<Aniimo>/modding/tools/Aniimor`, a LuaJIT 2.1 decompiler (ljd) at `<Aniimo>/modding/tools/luajit-decompiler`, and the Camera Axis Fix 1.1.0 release under `<Aniimo>/modding/reference/`. None of these are needed to *use* the installer.

To support a new game build (once the game has been launched once, so both resource copies are synced):

```sh
python dev/decompile_targets.py   # any Python: decompile the target scripts of the live build
python dev/generate_build.py      # Windows Python (or Wine): needs the game's xlua.dll
```

`generate_build.py` first recompiles the unmodified decompile. Every function the patch keeps or edits must reproduce the shipped bytecode exactly before any patch is written. It then checks the exact-size layout, idempotence, and that the local-only code adds no control/RPC calls. Add the new variants to `InstallerPort/PatchCatalog.cs` and pinned hashes to the C# tests.

```sh
dotnet run --project tests/InstallerPort.Tests/InstallerPort.Tests.csproj   # set ANIIMO_GAME_DIR if needed
python -m unittest discover -s tests -v                                        # legacy Python suite (Windows Python)
dotnet publish InstallerPort/InstallerPort.csproj -c Release -r <win-x64|linux-x64> --self-contained true \
  -p:PublishSingleFile=true -p:EnableCompressionInSingleFile=true -p:DebugType=none -o InstallerPort/dist/<rid>
```

The Python code under `app/` is the original prototype and patch generator. It includes earlier experimental probes, kept for reference.

## Credits

- Parts of the LuaJIT reader, bytecode editor, archive writer, and reversible installer are adapted from **Aniimo Smooth Movement 1.1.0** (MIT). See `THIRD_PARTY_NOTICES.md`.
- **Aniimo Camera Axis Fix 1.1.0** (MIT) is supported as an installer baseline.
- Opcode remapping and source research build on [Aniimor](https://github.com/arrietybeu/Aniimor).

Licensed under the MIT License (`LICENSE.txt`). Not affiliated with the developers of Aniimo.
