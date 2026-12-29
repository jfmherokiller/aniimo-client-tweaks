import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from luajit_compile import compile_source
from bytecode_edit import Chunk


class LuaJitCompileTests(unittest.TestCase):
    def test_compiles_source_with_the_games_xlua(self):
        game_root = ROOT.parents[2]
        xlua = game_root / "Aniimo_Data/Plugins/x86_64/xlua.dll"

        bytecode = compile_source(
            "local function restricted(self) return false end\nreturn restricted\n",
            "@xfs/luascripts/Mods/AniimoClientTweaks.lua",
            xlua,
        )

        self.assertTrue(bytecode.startswith(b"\x1bLJ"))
        chunk = Chunk(bytecode)
        self.assertGreaterEqual(len(chunk.protos), 2)
        self.assertTrue(any(proto.params == 1 for proto in chunk.protos))


if __name__ == "__main__":
    unittest.main()
