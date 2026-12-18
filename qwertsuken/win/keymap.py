"""Раскладки Windows: какой символ даёт клавиша (скан-код) в каждой установленной раскладке."""
import ctypes

from ..keymap_base import KeymapBase
from . import api

# язык раскладки (младшие 16 бит HKL — LANGID) -> код раскладки, как в Linux-версии
LANG_LAYOUT = {0x0409: "us", 0x0809: "gb", 0x1009: "us", 0x0C09: "gb", 0x0419: "ru", 0x0422: "ua"}

# скан-коды клавиш, печатающих символы (основной блок клавиатуры PC105)
TEXT_SCANS = list(range(0x02, 0x0E)) + list(range(0x10, 0x1C)) + list(range(0x1E, 0x2A)) + \
    list(range(0x2B, 0x36)) + [0x39, 0x56]   # 0x39 — пробел (не «текстовая», см. is_text_key)


class WinKeymap(KeymapBase):
    def __init__(self, hkls=None):
        super().__init__()
        self.hkls = list(hkls) if hkls is not None else api.installed_hkls()
        self.layouts = [LANG_LAYOUT.get((h or 0) & 0xFFFF, "xx") for h in self.hkls]
        self._cache = {}

    def keycodes(self):
        return TEXT_SCANS

    def group_of(self, hkl):
        """Номер раскладки по HKL окна (None — неизвестная)."""
        try:
            return self.hkls.index(hkl)
        except ValueError:
            lang = (hkl or 0) & 0xFFFF
            for i, h in enumerate(self.hkls):
                if (h or 0) & 0xFFFF == lang:
                    return i
            return None

    def char(self, scan, group, shift=False):
        key = (scan, group, shift)
        c = self._cache.get(key)
        if c is None:
            c = ""
            if group is not None and 0 <= group < len(self.hkls):
                hkl = self.hkls[group]
                vk = api.user32.MapVirtualKeyExW(scan, api.MAPVK_VSC_TO_VK_EX, hkl)
                if vk:
                    state = (ctypes.c_ubyte * 256)()
                    if shift:
                        state[api.VK_SHIFT] = state[api.VK_LSHIFT] = 0x80
                    buf = ctypes.create_unicode_buffer(8)
                    # флаг 4: не трогать состояние клавиатуры (мёртвые клавиши и т. п.)
                    n = api.user32.ToUnicodeEx(vk, scan, state, buf, 8, 4, hkl)
                    if n == 1 and buf.value and ord(buf.value[0]) >= 0x20:
                        c = buf.value[0]
            self._cache[key] = c
        return c
