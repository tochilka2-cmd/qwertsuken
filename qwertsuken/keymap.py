"""Раскладки клавиатуры через libxkbcommon: какой символ даёт клавиша в каждой группе.

Работает без X-сервера: карта строится из тех же имён (rules/model/layout/variant),
что и у сервера, поэтому символы совпадают с тем, что видит пользователь.
"""
import ctypes
import ctypes.util

from .keymap_base import LAYOUT_LANG, KeymapBase  # noqa: F401  (LAYOUT_LANG — для старого кода)

_xkb = ctypes.CDLL(ctypes.util.find_library("xkbcommon") or "libxkbcommon.so.0")


class _RuleNames(ctypes.Structure):
    _fields_ = [(n, ctypes.c_char_p) for n in ("rules", "model", "layout", "variant", "options")]


_xkb.xkb_context_new.restype = ctypes.c_void_p
_xkb.xkb_context_new.argtypes = [ctypes.c_int]
_xkb.xkb_keymap_new_from_names.restype = ctypes.c_void_p
_xkb.xkb_keymap_new_from_names.argtypes = [ctypes.c_void_p, ctypes.POINTER(_RuleNames), ctypes.c_int]
_xkb.xkb_keymap_key_get_syms_by_level.restype = ctypes.c_int
_xkb.xkb_keymap_key_get_syms_by_level.argtypes = [
    ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
    ctypes.POINTER(ctypes.POINTER(ctypes.c_uint32))]
_xkb.xkb_keysym_to_utf32.restype = ctypes.c_uint32
_xkb.xkb_keysym_to_utf32.argtypes = [ctypes.c_uint32]
_xkb.xkb_keysym_get_name.restype = ctypes.c_int
_xkb.xkb_keysym_get_name.argtypes = [ctypes.c_uint32, ctypes.c_char_p, ctypes.c_size_t]

class Keymap(KeymapBase):
    scan_offset = 8      # evdev: код клавиши X11 = скан-код + 8
    def __init__(self, layout="us,ru,ua", variant="", model="pc105", rules="evdev", options=""):
        super().__init__()
        self.layouts = layout.split(",")
        self._ctx = _xkb.xkb_context_new(0)
        names = _RuleNames(rules.encode(), model.encode(), layout.encode(),
                           variant.encode(), options.encode())
        self._km = _xkb.xkb_keymap_new_from_names(self._ctx, ctypes.byref(names), 0)
        if not self._km:
            raise RuntimeError(f"xkbcommon не смог собрать раскладку {layout!r}")
        self._cache = {}

    def keysym(self, keycode, group=0, level=0):
        out = ctypes.POINTER(ctypes.c_uint32)()
        n = _xkb.xkb_keymap_key_get_syms_by_level(self._km, keycode, group, level, ctypes.byref(out))
        return out[0] if n > 0 else 0

    def keysym_name(self, keycode, group=0, level=0):
        ks = self.keysym(keycode, group, level)
        buf = ctypes.create_string_buffer(64)
        _xkb.xkb_keysym_get_name(ks, buf, 64)
        return buf.value.decode()

    def char(self, keycode, group, shift=False):
        key = (keycode, group, shift)
        if key not in self._cache:
            ks = self.keysym(keycode, group, 1 if shift else 0)
            cp = _xkb.xkb_keysym_to_utf32(ks) if ks else 0
            self._cache[key] = chr(cp) if cp >= 0x20 and cp != 0x7F else ""
        return self._cache[key]

    def keycodes(self):
        return range(8, 256)
