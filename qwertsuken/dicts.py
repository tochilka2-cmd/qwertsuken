"""Словари: проверка слов через hunspell и модель буквенных биграмм для незнакомых слов.

hunspell — системная libhunspell (Linux), а если её нет (Windows, macOS) —
spylls, тот же hunspell на чистом Python. Словари (.aff/.dic) ищутся в системных
папках, в папке dicts рядом с программой и в $QWERTSUKEN_DICTS.
"""
import ctypes
import ctypes.util
import math
import os
import sys
from collections import Counter


def _dict_dirs():
    dirs = []
    if os.environ.get("QWERTSUKEN_DICTS"):
        dirs.append(os.environ["QWERTSUKEN_DICTS"])
    here = os.path.dirname(os.path.abspath(__file__))
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(here)   # PyInstaller или папка проекта
    dirs.append(os.path.join(base, "dicts"))
    dirs += ["/usr/share/hunspell", "/usr/share/myspell", "/usr/share/myspell/dicts",
             "/Library/Spelling", os.path.expanduser("~/Library/Spelling")]
    return dirs


HUNSPELL_DIRS = _dict_dirs()
DICT_NAMES = {"en": ["en_US", "en_GB"], "ru": ["ru_RU"], "uk": ["uk_UA"]}

# Однобуквенные слова: hunspell считает словом любую букву, поэтому держим свой список.
SINGLE_LETTER_WORDS = {"en": set("ai"), "ru": set("авиоксуяж"), "uk": set("авзіоуйя")}

_lib = None


def _hunspell_lib():
    """libhunspell или False, если её нет в системе."""
    global _lib
    if _lib is None:
        try:
            name = ctypes.util.find_library("hunspell-1.7") or "libhunspell-1.7.so.0"
            lib = ctypes.CDLL(name)
            lib.Hunspell_create.restype = ctypes.c_void_p
            lib.Hunspell_create.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
            lib.Hunspell_spell.restype = ctypes.c_int
            lib.Hunspell_spell.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
            _lib = lib
        except (OSError, AttributeError):
            _lib = False
    return _lib


def find_dict(lang):
    for d in HUNSPELL_DIRS:
        for n in DICT_NAMES.get(lang, []):
            base = os.path.join(d, n)
            if os.path.exists(base + ".dic") and os.path.exists(base + ".aff"):
                return base
    return None


class Dictionary:
    def __init__(self, lang, base):
        self.lang = lang
        lib = _hunspell_lib()
        if lib:
            h = lib.Hunspell_create((base + ".aff").encode(), (base + ".dic").encode())
            self._check = lambda w: bool(lib.Hunspell_spell(h, w.encode("utf-8")))
        else:
            from spylls.hunspell import Dictionary as _Spylls
            d = _Spylls.from_files(base)
            self._check = d.lookup
        self._cache = {}
        self.bigrams = BigramModel.from_dic(base + ".dic")
        self._ranks = None

    def rank(self, word):
        """Место слова в частотном списке (0 — самое частое) или None, если его там нет
        (или списка для языка нет)."""
        if self._ranks is None:
            self._ranks = {}
            path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "freq", self.lang + ".txt.gz")
            try:
                import gzip
                with gzip.open(path, "rt", encoding="utf-8") as f:
                    for i, line in enumerate(f):
                        self._ranks.setdefault(line.strip().replace("ё", "е"), i)
            except OSError:
                pass
        return self._ranks.get(word.lower().replace("ё", "е"))

    @property
    def has_ranks(self):
        self.rank("")
        return bool(self._ranks)

    def known(self, word):
        if not word:
            return False
        r = self._cache.get(word)
        if r is None:
            if len(word) == 1:
                r = word.lower() in SINGLE_LETTER_WORDS.get(self.lang, ())
            else:
                r = self._check(word)
            if len(self._cache) > 50000:
                self._cache.clear()
            self._cache[word] = r
        return r


class BigramModel:
    """Средний log P(буква | предыдущая) по слову; ^ и $ — границы слова."""

    def __init__(self, counts, alphabet):
        self.alphabet = alphabet
        self.V = len(alphabet) + 2
        self.counts = counts
        self.prev_totals = Counter()
        for (a, _b), n in counts.items():
            self.prev_totals[a] += n

    @classmethod
    def from_dic(cls, path):
        counts = Counter()
        alphabet = set()
        with open(path, encoding="utf-8", errors="ignore") as f:
            next(f, None)  # первая строка — число слов
            for line in f:
                w = line.split("/", 1)[0].strip().lower()
                if not w or not all(c.isalpha() or c == "'" for c in w):
                    continue
                alphabet.update(w)
                s = "^" + w + "$"
                for i in range(len(s) - 1):
                    counts[(s[i], s[i + 1])] += 1
        return cls(counts, alphabet)

    def score(self, word):
        w = word.lower()
        if not w:
            return -99.0
        s = "^" + w + "$"
        total = 0.0
        for i in range(len(s) - 1):
            a, b = s[i], s[i + 1]
            n = self.counts.get((a, b), 0)
            total += math.log((n + 0.1) / (self.prev_totals.get(a, 0) + 0.1 * self.V))
        return total / (len(s) - 1)


def load_dictionaries(langs):
    out = {}
    for lang in langs:
        base = find_dict(lang)
        if base:
            out[lang] = Dictionary(lang, base)
    return out
