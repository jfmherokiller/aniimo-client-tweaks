"""Compile Lua source with Aniimo's shipped xLua/LuaJIT runtime."""
import _ctypes
import ctypes
from pathlib import Path


class LuaCompileError(RuntimeError):
    pass


def compile_source(source, chunk_name, xlua_path):
    xlua_path = Path(xlua_path)
    if not xlua_path.is_file():
        raise LuaCompileError(f"xLua runtime not found: {xlua_path}")

    dll = ctypes.WinDLL(str(xlua_path))
    dll_handle = dll._handle
    state_type = ctypes.c_void_p
    writer_type = ctypes.WINFUNCTYPE(
        ctypes.c_int,
        state_type,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.c_void_p,
    )

    dll.luaL_newstate.argtypes = []
    dll.luaL_newstate.restype = state_type
    dll.luaL_loadbuffer.argtypes = [state_type, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p]
    dll.luaL_loadbuffer.restype = ctypes.c_int
    dll.lua_dump.argtypes = [state_type, writer_type, ctypes.c_void_p]
    dll.lua_dump.restype = ctypes.c_int
    dll.lua_tolstring.argtypes = [state_type, ctypes.c_int, ctypes.POINTER(ctypes.c_size_t)]
    dll.lua_tolstring.restype = ctypes.c_void_p
    dll.lua_close.argtypes = [state_type]
    dll.lua_close.restype = None

    state = dll.luaL_newstate()
    if not state:
        raise LuaCompileError("luaL_newstate failed")

    encoded = source.encode("utf-8")
    name = chunk_name.encode("utf-8")
    try:
        status = dll.luaL_loadbuffer(state, encoded, len(encoded), name)
        if status:
            size = ctypes.c_size_t()
            pointer = dll.lua_tolstring(state, -1, ctypes.byref(size))
            message = ctypes.string_at(pointer, size.value).decode("utf-8", "replace") if pointer else "unknown Lua syntax error"
            raise LuaCompileError(message)

        output = bytearray()

        @writer_type
        def writer(_state, pointer, size, _data):
            output.extend(ctypes.string_at(pointer, size))
            return 0

        status = dll.lua_dump(state, writer, None)
        if status:
            raise LuaCompileError(f"lua_dump failed with status {status}")
        if not output.startswith(b"\x1bLJ"):
            raise LuaCompileError("xLua emitted an unknown bytecode format")
        return bytes(output)
    finally:
        dll.lua_close(state)
        _ctypes.FreeLibrary(dll_handle)
        dll._handle = 0
