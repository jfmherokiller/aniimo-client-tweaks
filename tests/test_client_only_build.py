import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tests"))

from bytecode_edit import Chunk
from client_only_patch import build_entries
from source_patch import ENTRIES
from support import baseline_file


def signature(function):
    return function.flags, function.params, function.frame, function.uv, function.keys, function.code


def method(chunk, name):
    try:
        return chunk.named(name)[2]
    except Exception:
        matches = []
        for owner in chunk.functions:
            for index, key in enumerate(owner.keys[:-1]):
                child = owner.keys[index + 1]
                if key == name and isinstance(child, tuple) and child[0] == "child":
                    matches.append(chunk.functions[child[1]])
        if len(matches) != 1:
            raise
        return matches[0]


class ClientOnlyBuildTests(unittest.TestCase):
    def setUp(self):
        self.game_root = ROOT.parents[2]
        self.source_root = self.game_root / "modding/tools/Aniimor/client"
        self.xlua = self.game_root / "Aniimo_Data/Plugins/x86_64/xlua.dll"
        archive_relative = "Aniimo_Data/StreamingAssets/cvs/res/lua/LuaScripts.xdf"
        archive = baseline_file(self.game_root, archive_relative)
        with zipfile.ZipFile(archive) as package:
            self.original = {entry: package.read(entry) for entry in ENTRIES}

    def test_build_preserves_normal_server_twining_methods(self):
        patched, detail = build_entries(self.original, self.source_root, self.xlua)
        self.assertEqual("patched", detail["state"])

        before = Chunk(self.original[ENTRIES[0]])
        after = Chunk(patched[ENTRIES[0]])
        for method_name in ("isForbidControlPet", "requestSwitchToPet", "requestSwitchToPlayer", "switchToPet", "switchControl"):
            self.assertEqual(signature(method(before, method_name)), signature(method(after, method_name)), method_name)

        local_enter = method(after, "enterRestrictedLocalTwining")
        self.assertFalse(any(isinstance(key, str) and (key.startswith("RPC_") or key == "serverMsg") for key in local_enter.keys))
        self.assertNotIn("controlEntity", local_enter.keys)

    def test_build_is_idempotent(self):
        patched, _ = build_entries(self.original, self.source_root, self.xlua)
        repeated, detail = build_entries(patched, self.source_root, self.xlua)
        self.assertEqual("equal", detail["state"])
        self.assertEqual(patched, repeated)
        self.assertEqual(set(ENTRIES), set(detail["after"]))


if __name__ == "__main__":
    unittest.main()
