"""Общая часть раскладок (без привязки к ОС).

Подкласс задаёт self.layouts (код раскладки на группу: us, ru, ua…),
char(keycode, group, shift) и keycodes() — коды клавиш, которые стоит перебирать.
"""

# Код раскладки -> язык словаря
LAYOUT_LANG = {"us": "en", "gb": "en", "ru": "ru", "ua": "uk"}


# Буквенный блок клавиатуры по рядам, в скан-кодах PC (в X11 код клавиши = скан-код + 8).
# Ряды сдвинуты: клавиша ряда ниже стоит между клавишами i и i+1 ряда выше.
LETTER_ROWS = [list(range(0x10, 0x1C)), list(range(0x1E, 0x29)), list(range(0x2C, 0x36))]


class KeymapBase:
    layouts = []
    scan_offset = 0      # код клавиши = скан-код + scan_offset

    def __init__(self):
        self._rev = {}

    def char(self, keycode, group, shift=False):
        raise NotImplementedError

    def keycodes(self):
        raise NotImplementedError

    def neighbors(self, keycode):
        """Соседние клавиши буквенного блока (для поиска опечаток)."""
        nb = getattr(self, "_nb", None)
        if nb is None:
            nb, o, rows = {}, self.scan_offset, LETTER_ROWS
            for r, row in enumerate(rows):
                for i, sc in enumerate(row):
                    near = [row[j] for j in (i - 1, i + 1) if 0 <= j < len(row)]
                    if r > 0:
                        near += [rows[r - 1][j] for j in (i, i + 1) if j < len(rows[r - 1])]
                    if r + 1 < len(rows):
                        near += [rows[r + 1][j] for j in (i - 1, i) if 0 <= j < len(rows[r + 1])]
                    nb[sc + o] = [n + o for n in near]
            self._nb = nb
        return nb.get(keycode, [])

    def letter_keys(self):
        return [sc + self.scan_offset for row in LETTER_ROWS for sc in row]

    def lang(self, group):
        if group is not None and 0 <= group < len(self.layouts):
            return LAYOUT_LANG.get(self.layouts[group])
        return None

    def group_for(self, lang):
        """Первая группа с этим языком (у пользователя бывает us дважды)."""
        for i, lay in enumerate(self.layouts):
            if LAYOUT_LANG.get(lay) == lang:
                return i
        return None

    def render(self, keys, group):
        """Строка, которую дали бы нажатия keys [(keycode, shift)] в группе group."""
        return "".join(self.char(kc, group, sh) for kc, sh in keys)

    def is_text_key(self, keycode):
        """Клавиша печатает символ (не пробел) хоть в одной раскладке."""
        for g in range(len(self.layouts)):
            c = self.char(keycode, g)
            if c and not c.isspace():
                return True
        return False

    def _reverse(self, group):
        rev = self._rev.get(group)
        if rev is None:
            rev = {}
            for kc in self.keycodes():
                for sh in (False, True):
                    c = self.char(kc, group, sh)
                    if c and c not in rev:
                        rev[c] = (kc, sh)
            self._rev[group] = rev
        return rev

    def key_for(self, ch, group):
        """(keycode, shift), дающие ch в группе, или None."""
        return self._reverse(group).get(ch)

    def keys_for(self, text, group):
        """Обратное отображение: какие нажатия дают text в группе."""
        return [self._reverse(group)[c] for c in text]
