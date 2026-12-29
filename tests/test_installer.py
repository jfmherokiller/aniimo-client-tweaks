import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))

from installer import check, install, restore
from source_patch import ENTRIES
from support import baseline_file


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.game_root = ROOT.parents[2]
        self.temp = tempfile.TemporaryDirectory()
        self.copy = Path(self.temp.name) / "Aniimo"
        target = self.copy / "Aniimo_Data/StreamingAssets/cvs/res/lua"
        target.mkdir(parents=True)
        shutil.copy2(self.game_root / "Aniimo.exe", self.copy / "Aniimo.exe")
        archive_relative = "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts.xdf"
        index_relative = "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts.xdt"
        shutil.copy2(baseline_file(self.game_root, archive_relative), target / "LuaScripts.xdf")
        shutil.copy2(baseline_file(self.game_root, index_relative), target / "LuaScripts.xdt")

        source_tree = self.game_root / "modding/tools/Aniimor/client"
        target_tree = self.copy / "modding/tools/Aniimor/client"
        for entry in ENTRIES:
            destination = target_tree / entry
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_tree / entry, destination)

        source_xlua = self.game_root / "Aniimo_Data/Plugins/x86_64/xlua.dll"
        target_xlua = self.copy / "Aniimo_Data/Plugins/x86_64/xlua.dll"
        target_xlua.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_xlua, target_xlua)

        self.archive = target / "LuaScripts.xdf"
        self.index = target / "LuaScripts.xdt"
        self.before = (sha256(self.archive), sha256(self.index))

    def tearDown(self):
        self.temp.cleanup()

    def test_install_and_restore_are_exact_and_reversible(self):
        status = check(self.copy)
        self.assertEqual("compatible", status["state"])
        self.assertEqual(2, status["files_to_change"])

        installed = install(self.copy)
        self.assertEqual("installed", installed["state"])
        self.assertNotEqual(self.before, (sha256(self.archive), sha256(self.index)))
        self.assertEqual("already_equal", check(self.copy)["state"])

        restored = restore(self.copy)
        self.assertEqual("restored", restored["state"])
        self.assertEqual(self.before, (sha256(self.archive), sha256(self.index)))
    def test_restore_accepts_game_synced_equivalent_resource_copy(self):
        secondary = self.copy / "Aniimo_Data/cvs/res/lua"
        secondary.mkdir(parents=True)
        files = (
            (self.archive, b"primary-patched"),
            (self.index, b"primary-index"),
            (secondary / "LuaScripts.xdf", b"secondary-patched"),
            (secondary / "LuaScripts.xdt", b"secondary-index"),
        )
        generation = "1" * 32
        records = []
        for path, patched in files:
            relative = path.relative_to(self.copy).as_posix()
            before = ("original-" + relative).encode("ascii")
            path.write_bytes(patched)
            backup = self.copy / ".aniimo-client-tweaks/backups" / generation / relative
            backup.parent.mkdir(parents=True, exist_ok=True)
            backup.write_bytes(before)
            records.append({
                "relative": relative,
                "before": hashlib.sha256(before).hexdigest(),
                "after": hashlib.sha256(patched).hexdigest(),
            })

        # Aniimo synchronizes the primary resource pair over the secondary copy.
        (secondary / "LuaScripts.xdf").write_bytes(b"primary-patched")
        (secondary / "LuaScripts.xdt").write_bytes(b"primary-index")
        state = self.copy / ".aniimo-client-tweaks/active.json"
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(json.dumps({
            "schema": 1,
            "generation": generation,
            "status": "installed",
            "files": records,
            "resources": [],
        }), encoding="utf-8")

        restored = restore(self.copy)
        self.assertEqual("restored", restored["state"])
        primary_by_name = {
            Path(record["relative"]).name: record
            for record in records
            if "StreamingAssets" in record["relative"]
        }
        for record in records:
            expected = primary_by_name[Path(record["relative"]).name]["before"]
            self.assertEqual(expected, sha256(self.copy / record["relative"]))
    def test_restore_accepts_duplicate_equivalent_resource_records(self):
        secondary = self.copy / "Aniimo_Data/cvs/res/lua"
        secondary.mkdir(parents=True)
        generation = "2" * 32
        records = []
        for base in (self.archive.parent, secondary):
            for name in ("LuaScripts.xdf", "LuaScripts.xdt"):
                path = base / name
                before = ("original-" + name).encode("ascii")
                after = ("patched-" + name).encode("ascii")
                path.write_bytes(after)
                relative = path.relative_to(self.copy).as_posix()
                backup = self.copy / ".aniimo-client-tweaks/backups" / generation / relative
                backup.parent.mkdir(parents=True, exist_ok=True)
                backup.write_bytes(before)
                records.append({"relative": relative,
                                "before": hashlib.sha256(before).hexdigest(),
                                "after": hashlib.sha256(after).hexdigest()})
        state = self.copy / ".aniimo-client-tweaks/active.json"
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(json.dumps({"schema": 1, "generation": generation,
                                     "status": "installed", "files": records,
                                     "resources": []}), encoding="utf-8")

        restored = restore(self.copy)
        self.assertEqual("restored", restored["state"])
        for record in records:
            self.assertEqual(record["before"], sha256(self.copy / record["relative"]))


if __name__ == "__main__":
    unittest.main()
