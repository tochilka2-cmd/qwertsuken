"""Решает, набрано ли слово не в той раскладке и в какую его перевести."""
from collections import deque
from dataclasses import dataclass

WORD_INNER = set("'-’ʼ")


def core(text):
    """Слово без знаков по краям; None, если внутри цифры/точки/@ (URL, код, пароль)."""
    i, j = 0, len(text)
    while i < j and not text[i].isalpha():
        i += 1
    while j > i and not text[j - 1].isalpha():
        j -= 1
    w = text[i:j]
    if not w:
        return None
    if any(not (c.isalpha() or c in WORD_INNER) for c in w):
        return None
    return w


@dataclass
class Decision:
    group: int
    lang: str
    word: str
    reason: str


class Detector:
    # Насколько чужой язык должен быть «правдоподобнее» по биграммам (нат на биграмму),
    # чтобы переключить слово, которого нет ни в одном словаре.
    BIGRAM_MARGIN = 1.0
    BIGRAM_MIN_LEN = 5
    BIGRAM_CUR_MAX = -3.0  # и само набранное слово должно выглядеть неестественно

    def __init__(self, keymap, dictionaries, exceptions=None, learned=None):
        self.km = keymap
        self.dicts = dictionaries
        self.exceptions = exceptions if exceptions is not None else set()
        self.learned = learned if learned is not None else {}  # набранное -> язык
        self.history = deque(maxlen=3)  # языки последних слов
        cyr = [l for l in ("ru", "uk") if l in dictionaries and keymap.group_for(l) is not None]
        self.last_cyr = cyr[0] if cyr else None

    def note_word(self, lang):
        if lang:
            self.history.append(lang)
            if lang in ("ru", "uk"):
                self.last_cyr = lang

    def context_lang(self):
        """Язык, если последние два слова на нём."""
        if len(self.history) >= 2 and self.history[-1] == self.history[-2]:
            return self.history[-1]
        return None

    def known(self, lang, word):
        d = self.dicts.get(lang)
        return bool(d and d.known(word))

    def _rank(self, lang, word):
        """Место в частотном списке; слова не из списка — в самый конец."""
        r = self.dicts[lang].rank(word)
        return 60000 if r is None else r

    def classify(self, keys, group):
        """Язык набранного слова как есть (для истории), или None."""
        lang = self.km.lang(group)
        w = core(self.km.render(keys, group))
        if lang and w and self.known(lang, w):
            return lang
        return None

    def alternatives(self, cur_lang):
        if cur_lang == "en":
            alts = [l for l in ("ru", "uk") if l in self.dicts and self.km.group_for(l) is not None]
            # при равенстве выигрывает кириллица, которой пользовались последней
            alts.sort(key=lambda l: l != self.last_cyr)
            return alts
        if cur_lang in ("ru", "uk") and "en" in self.dicts and self.km.group_for("en") is not None:
            return ["en"]
        return []

    def other_lang(self, cur_lang):
        """Куда переключать вручную."""
        if cur_lang == "en":
            return self.last_cyr
        return "en"

    def retro_count(self, prev_words, decision, limit=2):
        """Сколько предыдущих (не исправленных) слов перевести вместе с текущим.

        prev_words: [(keys, group)] — последний элемент ближе всего к текущему слову.
        Берём слово, только если в своей раскладке оно не слово, а в новой — слово
        (так «z» перед «yt pyf.» становится «я»).
        """
        count = 0
        for keys, group in reversed(prev_words[-limit:]):
            if self.km.lang(group) == decision.lang:
                break
            cur = core(self.km.render(keys, group))
            alt = core(self.km.render(keys, decision.group))
            if self.km.render(keys, group).lower() in self.exceptions:
                break            # перевод этого слова уже отменили
            raw = self.km.render(keys, group)
            cur_lang = self.km.lang(group)
            if cur_lang == "en" and raw[0] in ",;]":
                cur = None       # «,s» — точно не английское слово
            if cur and self.known(cur_lang, cur) and not (
                    len(cur) > 1 and alt and self._rank(decision.lang, alt) < self._rank(cur_lang, cur)):
                break            # это настоящее слово, и более частое, чем его «перевод»
            if not alt or alt.lower() in self.exceptions or not self.known(decision.lang, alt):
                break
            count += 1
        return count

    def decide(self, keys, group):
        cur_lang = self.km.lang(group)
        if not keys or cur_lang not in self.dicts:
            return None
        cur_text = self.km.render(keys, group)
        if cur_text.lower() in self.exceptions:
            return None
        want = self.learned.get(cur_text.lower())
        if want and want != cur_lang and self.km.group_for(want) is not None:
            g = self.km.group_for(want)
            return Decision(g, want, self.km.render(keys, g), "выучено")
        # cur is None: внутри есть знаки (точка, ;, цифры). Это может быть URL/код,
        # а может быть «gthtrk.xfnm» = «переключать». Такое переводим только по словарю.
        cur = core(cur_text)
        cur_ok = cur is not None and self.known(cur_lang, cur)
        ctx = self.context_lang()

        cands = []
        for lang in self.alternatives(cur_lang):
            g = self.km.group_for(lang)
            w = core(self.km.render(keys, g))
            if w is None:
                continue
            cands.append((lang, g, w, self.known(lang, w)))
        if not cands:
            return None

        valid = [c for c in cands if c[3]]
        n = len(cur) if cur is not None else len(keys)

        if valid:
            lang, g, w, _ = valid[0]
            if len(w) <= 2 and any(c.isdigit() for c in cur_text):
                return None      # «20th», «5th» — не «ер»
            if cur_lang == "en" and len(cur_text) > 1 and self._rank(lang, w) < 60000 and (
                    cur_text[0] in ",;]" or (cur_text[-1] in "[`" and cur_text[0] != "`")):
                # английское слово так не начинается и не кончается: «,s» — «бы», «b[» — «их»
                return Decision(g, lang, w, "знаки")
            if not cur_ok:
                if n == 1 and ctx != lang:
                    return None  # одна буква без контекста — слишком рискованно
                return Decision(g, lang, w, "словарь")
            # оба варианта — настоящие слова: решает, какое из них употребительнее
            if self.dicts[cur_lang].has_ranks and self.dicts[lang].has_ranks:
                factor, extra = {lang: (2, 0), cur_lang: (30, 300)}.get(ctx, (8, 100))
                if n > 1 and self._rank(lang, w) * factor + extra < self._rank(cur_lang, cur):
                    return Decision(g, lang, w, "частота")
                return None
            if n <= 3 and ctx == lang and cur_lang != ctx:
                return Decision(g, lang, w, "контекст")
            return None

        if cur is None or cur_ok or n < self.BIGRAM_MIN_LEN:
            return None
        cur_score = self.dicts[cur_lang].bigrams.score(cur)
        best = max(cands, key=lambda c: self.dicts[c[0]].bigrams.score(c[2]))
        alt_score = self.dicts[best[0]].bigrams.score(best[2])
        if cur_score <= self.BIGRAM_CUR_MAX and alt_score - cur_score >= self.BIGRAM_MARGIN:
            return Decision(best[1], best[0], best[2], f"биграммы {alt_score - cur_score:.1f}")
        return None

    TYPO_MIN_LEN = 5

    def fix_typo(self, keys, group):
        """Опечатка в своей раскладке: соседняя клавиша, переставленные, лишняя или
        пропущенная буква. Возвращает (новые_keys, слово) или None, если вариант не один.

        Только строчные слова от 5 букв: имена, сокращения и короткий сленг не трогаем."""
        lang = self.km.lang(group)
        if lang not in self.dicts or not keys:
            return None
        text = self.km.render(keys, group)
        if text.lower() in self.exceptions or text.lower() in self.learned:
            return None
        chars = [self.km.char(kc, group, sh) for kc, sh in keys]
        i0, j0 = 0, len(chars)
        while i0 < j0 and not chars[i0].isalpha():
            i0 += 1
        while j0 > i0 and not chars[j0 - 1].isalpha():
            j0 -= 1
        word = "".join(chars[i0:j0])
        if len(word) < self.TYPO_MIN_LEN or not word.isalpha() or not word.islower():
            return None
        if self.known(lang, word):
            return None
        if self.dicts[lang].rank(word) is not None:
            return None          # слова нет в словаре, но им пользуются («капец», «норм»)
        letters = [kc for kc in self.km.letter_keys() if self.km.char(kc, group).isalpha()]
        mid = list(keys[i0:j0])

        def variants():
            n = len(mid)
            for i in range(n - 1):                      # переставленные соседние
                if mid[i] != mid[i + 1]:
                    yield 0, mid[:i] + [mid[i + 1], mid[i]] + mid[i + 2:]
            for i in range(n):                          # соседняя клавиша вместо нужной
                for kc in self.km.neighbors(mid[i][0]):
                    yield 1, mid[:i] + [(kc, False)] + mid[i + 1:]
            for i in range(1, n - 1):                   # лишняя буква внутри слова
                yield 1, mid[:i] + mid[i + 1:]
            for i in range(n + 1):                      # пропущенная буква
                for kc in letters:
                    yield 2, mid[:i] + [(kc, False)] + mid[i:]

        found = {}
        for rank, v in variants():
            w = "".join(self.km.char(kc, group, sh) for kc, sh in v)
            if w == word or not w.isalpha() or w in found or len(w) < self.TYPO_MIN_LEN:
                continue
            if self.known(lang, w):
                found[w] = (rank, v)
        if not found:
            return None
        w = self._pick_typo(lang, list(found))
        if w is None:
            return None
        new_keys = list(keys[:i0]) + found[w][1] + list(keys[j0:])
        return new_keys, self.km.render(new_keys, group)

    def _pick_typo(self, lang, words):
        """Из вариантов исправления выбрать слово по частоте.

        Есть частотный список: берём самое частое, если оно в списке и заметно частее
        второго («привиет»: «привет» — да, «приврет» — редкое). Списка нет — только
        единственный вариант."""
        d = self.dicts[lang]
        if len(words) == 1 and (lang != "en" or d.rank(words[0]) is not None):
            # вариант один («клавиатрура» → «клавиатура»); в английском — только частое
            # слово, иначе страдают термины из программирования (utils → utile)
            return words[0]
        if not d.has_ranks:
            return None
        ranked = sorted((d.rank(w) if d.rank(w) is not None else 10 ** 9, w) for w in words)
        best_rank, best = ranked[0]
        if best_rank >= 10 ** 9:
            return None                  # ни одного употребительного слова — не трогаем
        if len(ranked) > 1 and ranked[1][0] < 3 * best_rank + 100:
            return None                  # два похожих по частоте варианта — не угадываем
        return best

    def convert_text(self, text):
        """Перевод произвольного текста (выделения) в другую раскладку.

        Возвращает (keys, target_group, новый_текст) или None, если в тексте есть символы,
        которых нет на клавиатуре.
        """
        lat = sum(1 for c in text if c.isalpha() and c.isascii())
        cyr = sum(1 for c in text if c.isalpha() and not c.isascii())
        if not lat and not cyr:
            return None
        if lat >= cyr:
            src_lang, dst_lang = "en", self.last_cyr
        else:
            src_lang = "uk" if any(c in "іїєґІЇЄҐ" for c in text) else "ru"
            if self.km.group_for(src_lang) is None:
                src_lang = "ru" if src_lang == "uk" else "uk"
            dst_lang = "en"
        src, dst = self.km.group_for(src_lang), self.km.group_for(dst_lang) if dst_lang else None
        if src is None or dst is None:
            return None
        keys = []
        for ch in text:
            k = self.km.key_for(ch, src)
            if k is None and ch == "\n":
                k = ("Return", False)
            if k is None:
                k = self.km.key_for(ch, dst)  # символ, одинаковый в обеих (цифры и т.п.)
                if k is None or self.km.char(k[0], dst, k[1]) != ch:
                    return None
                # такой символ в целевой раскладке печатается теми же нажатиями — ок
            keys.append(k)
        new = "".join("\n" if kc == "Return" else self.km.char(kc, dst, sh) for kc, sh in keys)
        return keys, dst, new
