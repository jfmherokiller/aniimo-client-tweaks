import io
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))

from archive_patch import read_json
from bytecode_edit import Chunk
from speedstam_patch import (ATTRIBUTE_ENTRY, ATTRIBUTE_MARKERS, ENTRIES, STAMINA_ENTRY,
                             STAMINA_MARKER, transform)
from support import baseline_file

GAME_ROOT = ROOT.parents[2]
RESOURCES = "Aniimo_Data/StreamingAssets/cvs/res/lua"


@unittest.skipUnless((GAME_ROOT / RESOURCES / "LuaScripts.xdf").is_file(),
                     "Aniimo resources are not available")
class SpeedstamPatchTests(unittest.TestCase):
    def _pair(self):
        """A clean baseline plus the decompile of its own build; falls back to the live game."""
        archive_path = baseline_file(GAME_ROOT, RESOURCES + "/LuaScripts.xdf")
        index_path = baseline_file(GAME_ROOT, RESOURCES + "/LuaScripts.xdt")
        build = read_json(index_path.read_bytes()).get("CMVersion")
        source_root = GAME_ROOT / f"modding/docs/decompiled/{build}"
        if not source_root.is_dir():
            archive_path = GAME_ROOT / RESOURCES / "LuaScripts.xdf"
            index_path = GAME_ROOT / RESOURCES / "LuaScripts.xdt"
            build = read_json(index_path.read_bytes()).get("CMVersion")
            source_root = GAME_ROOT / f"modding/docs/decompiled/{build}"
        if not source_root.is_dir():
            self.skipTest(f"no decompiled sources for build {build}")
        return archive_path, index_path, source_root, build

    def _check_markers(self, after):
        stam = Chunk(after.read(STAMINA_ENTRY))
        attr = Chunk(after.read(ATTRIBUTE_ENTRY))
        cost = stam.named("costStamina")[2]
        self.assertIn(STAMINA_MARKER.encode(), cost.raw)
        speed = attr.named("getRawSpeed")[2]
        for marker in ATTRIBUTE_MARKERS:
            self.assertIn(marker, speed.keys)
        for method in (cost, speed):
            keys = [k for k in method.keys if isinstance(k, str)]
            self.assertFalse(any(k.startswith("RPC_") for k in keys), keys)

    def test_speedstam_balances_exact_size_and_is_idempotent(self):
        archive_path, index_path, source_root, build = self._pair()
        archive = archive_path.read_bytes()
        index = index_path.read_bytes()
        xlua = GAME_ROOT / "Aniimo_Data/Plugins/x86_64/xlua.dll"
        patched_archive, patched_index, detail = transform(archive, index, source_root, xlua)
        self.assertEqual(build, detail["build"])
        self.assertEqual(list(ENTRIES), detail["entries"])
        if detail["state"] == "equal":
            # The game already carries the patch; verify markers and stability.
            self.assertEqual(archive, patched_archive)
            self.assertEqual(index, patched_index)
            equal_archive, equal_index, equal_detail = transform(patched_archive, patched_index,
                                                                 source_root, xlua)
            self.assertEqual("equal", equal_detail["state"])
            with zipfile.ZipFile(io.BytesIO(patched_archive)) as after:
                self._check_markers(after)
            return
        self.assertEqual("patched", detail["state"])
        self.assertEqual(len(archive), len(patched_archive))
        self.assertEqual(len(index), len(patched_index))
        equal_archive, equal_index, equal_detail = transform(patched_archive, patched_index,
                                                             source_root, xlua)
        self.assertEqual("equal", equal_detail["state"])
        self.assertEqual(patched_archive, equal_archive)
        self.assertEqual(patched_index, equal_index)
        with zipfile.ZipFile(io.BytesIO(archive)) as before, \
                zipfile.ZipFile(io.BytesIO(patched_archive)) as after:
            self.assertEqual(before.namelist(), after.namelist())
            for info in before.infolist():
                other = after.getinfo(info.filename)
                self.assertEqual(info.header_offset, other.header_offset)
                self.assertEqual(info.file_size, other.file_size)
                if info.filename not in ENTRIES:
                    self.assertEqual(before.read(info.filename), after.read(info.filename))
            self._check_markers(after)


if __name__ == "__main__":
    unittest.main()