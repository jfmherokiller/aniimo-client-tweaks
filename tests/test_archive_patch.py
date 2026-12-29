import hashlib
import io
import json
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))

from archive_patch import transform
from source_patch import ENTRIES
from support import baseline_file


def md5(data):
    return hashlib.md5(data).hexdigest()


class ArchivePatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        game_root = ROOT.parents[2]
        archive_relative = "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts.xdf"
        index_relative = "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts.xdt"
        cls.archive = baseline_file(game_root, archive_relative).read_bytes()
        cls.index = baseline_file(game_root, index_relative).read_bytes()
        cls.source_root = game_root / "modding/tools/Aniimor/client"
        cls.xlua = game_root / "Aniimo_Data/Plugins/x86_64/xlua.dll"

    def test_updates_archive_and_index_without_changing_other_payloads(self):
        new_archive, new_index, detail = transform(
            self.archive, self.index, self.source_root, self.xlua
        )
        metadata = json.loads(new_index)

        self.assertEqual("patched", detail["state"])
        self.assertEqual(len(new_archive), metadata["CMDataLen"])
        self.assertEqual(md5(new_archive), metadata["CMDataMD5"])

        with zipfile.ZipFile(io.BytesIO(self.archive)) as old_zip, zipfile.ZipFile(io.BytesIO(new_archive)) as new_zip:
            self.assertEqual(old_zip.namelist(), new_zip.namelist())
            for name in old_zip.namelist():
                if name in ENTRIES:
                    self.assertNotEqual(old_zip.read(name), new_zip.read(name))
                else:
                    self.assertEqual(old_zip.read(name), new_zip.read(name))

    def test_transform_is_idempotent(self):
        patched_archive, patched_index, _ = transform(
            self.archive, self.index, self.source_root, self.xlua
        )
        second_archive, second_index, detail = transform(
            patched_archive, patched_index, self.source_root, self.xlua
        )

        self.assertEqual(patched_archive, second_archive)
        self.assertEqual(patched_index, second_index)
        self.assertEqual("equal", detail["state"])


if __name__ == "__main__":
    unittest.main()
