"""Логика переключателя: копит нажатия текущего слова, на пробеле решает и исправляет."""
import os
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from .detector import Detector
from .dicts import load_dictionaries
from .keymap import Keymap
from . import store
from .x11 import CinnamonLayouts, Output, Query, Recorder

SOUND_FILE = "/usr/share/sounds/freedesktop/stereo/audio-volume-change.oga"

MODIFIER_NAMES = {"Control_L", "Control_R", "Alt_L", "Alt_R", "Super_L", "Super_R", "Meta_L",
                  "Meta_R", "ISO_Level3_Shift", "Hyper_L", "Hyper_R"}
SHIFT_NAMES = {"Shift_L", "Shift_R"}
DOUBLE_SHIFT_WINDOW = 0.4
TRACE = bool(os.environ.get('QWERTSUKEN_TRACE'))
LAYOUT_SETTLE = 0.06          # с: пауза после переключения раскладки перед вводом


@dataclass
class Word:
    keys: list
    group: int                    # в какой раскладке слово сейчас на экране
    corrected: bool = False
    orig_group: int = None        # до автоисправления (для отмены)
    orig_keys: list = None        # нажатия до исправления опечатки (для отмены)
    retro: int = 0                # сколько предыдущих слов исправлено вместе с этим


@dataclass
class State:
    buf: list = field(default_factory=list)   # [(keycode, shift)] текущего слова
    buf_group: int = 0
    buf_manual: int = None                     # текущее слово переведено вручную из этой группы
    words: list = field(default_factory=list)  # слова подряд, каждое + один пробел
    win: int = 0                               # окно, где набирались эти слова


class Switcher:
    def __init__(self, debug=False):
        self.debug = debug
        self.cfg = store.load_config()
        self.enabled = bool(self.cfg["enabled"])
        self.suspended = False     # окно настроек ловит клавишу — ничего не делаем
        self.query = Query()
        rules, model, layout, variant, options = self.query.xkb_names()
        self.km = Keymap(layout or "us,ru", variant, model or "pc105", rules or "evdev", options)
        langs = {self.km.lang(g) for g in range(len(self.km.layouts))} - {None}
        self.all_dicts = load_dictionaries(sorted(langs))
        self.dicts = self._enabled_dicts()
        missing = langs - set(self.all_dicts)
        if missing:
            print("qwertsuken: нет словарей hunspell для", ", ".join(sorted(missing)),
                  "— поставь: sudo apt install", " ".join(
                      {"uk": "hunspell-uk", "ru": "hunspell-ru", "en": "hunspell-en-us"}[l]
                      for l in sorted(missing)))
        self.det = Detector(self.km, self.dicts, store.load_exceptions(), store.load_learned())
        self.out = Output()
        if CinnamonLayouts.available():
            try:
                self.out.set_backend(CinnamonLayouts(self.km.layouts))
            except Exception as e:
                print("qwertsuken: D-Bus Cinnamon недоступен, переключаю через XKB:", e)
        self.st = State()
        self.expected = deque()
        self.expected_at = 0.0
        self.fix = None
        self.mods = set()
        self.shift = set()
        self.last_shift_tap = 0.0
        self.shift_clean = False   # между нажатием и отпусканием Shift не было других клавиш
        self.pending_selection = False  # Shift+Pause: ждём отпускания Shift
        self.pending_manual = False     # Pause нажата посреди исправления — выполним после
        self.listeners = []        # колбэки для иконки
        self.option_listeners = []  # колбэки (ключ, значение) при смене настройки
        self.clip = None            # история буфера (создаётся вместе с треем)
        self._ev_group = None       # раскладка, в которой нажата текущая клавиша
        self._delay = max(0, float(self.cfg.get("key_delay_ms", 1))) / 1000
        self._kc = self._find_keycodes()
        self.recorder = Recorder(self.on_event)

    # --- служебное ---------------------------------------------------------
    def _find_keycodes(self):
        names = {}
        for kc in range(8, 256):
            n = self.km.keysym_name(kc, 0, 0)
            if n and n not in names:
                names[n] = kc
        self.kc_name = {kc: self.km.keysym_name(kc, 0, 0) for kc in range(8, 256)}
        return names

    def log(self, *a):
        if self.debug or self.cfg.get("log_words"):
            print("qwertsuken:", *a, flush=True)

    def _enabled_dicts(self):
        langs = self.cfg.get("languages") or list(self.all_dicts)
        return {l: d for l, d in self.all_dicts.items() if l in langs}

    def _notify(self):
        for cb in self.listeners:
            cb()

    def set_option(self, key, value):
        """Изменить настройку на лету (из окна настроек или трея) и сохранить."""
        self.cfg[key] = value
        store.save_config(self.cfg)
        if key == "enabled":
            self.enabled = bool(value)
            self.reset()
        elif key == "languages":
            self.dicts = self._enabled_dicts()
            self.det.dicts = self.dicts
            cyr = [l for l in ("ru", "uk") if l in self.dicts]
            if self.det.last_cyr not in cyr:
                self.det.last_cyr = cyr[0] if cyr else None
            self.reset()
        elif key == "key_delay_ms":
            self._delay = max(0, float(value)) / 1000
        for cb in self.option_listeners:
            cb(key, value)
        self._notify()

    def set_enabled(self, value):
        self.set_option("enabled", bool(value))

    def reset(self):
        self.st.buf = []
        self.st.buf_manual = None
        self.st.words = []

    # исключения: «никогда не исправлять»
    def add_exception(self, text):
        self.det.exceptions.add(text.lower())
        store.save_exceptions(self.det.exceptions)

    def remove_exception(self, text):
        self.det.exceptions.discard(text.lower())
        store.save_exceptions(self.det.exceptions)

    # выученное: «всегда исправлять»
    def learn(self, text, lang):
        """Запомнить: набранное text всегда переводить в lang (lang=None — забыть)."""
        text = text.lower()
        if lang:
            self.det.learned[text] = lang
        elif self.det.learned.pop(text, None) is None:
            return
        store.save_learned(self.det.learned)

    def typed_form(self, word, lang):
        """Как выглядит слово word (на языке lang), набранное не в той раскладке.
        Возвращает (набранное, lang) — пару для learn(), или None."""
        src = self.km.group_for(lang)
        if src is None:
            return None
        try:
            keys = self.km.keys_for(word, src)
        except KeyError:
            return None
        wrong = "en" if lang != "en" else (self.det.last_cyr or "ru")
        g = self.km.group_for(wrong)
        return (self.km.render(keys, g), lang) if g is not None else None

    def paste_keys(self, terminal=False):
        """Нажать Ctrl+V (в терминале Ctrl+Shift+V) — для вставки из истории буфера."""
        ctrl, shift = self._kc["Control_L"], self._kc["Shift_L"]
        v = self.km.key_for("v", 0)
        if not v:
            return
        self._press(ctrl, True)
        if terminal:
            self._press(shift, True)
        self._tap(v[0])
        if terminal:
            self._press(shift, False)
        self._press(ctrl, False)
        self.reset()

    def play_sound(self):
        if self.cfg.get("sound") and os.path.exists(SOUND_FILE):
            try:
                subprocess.Popen(["paplay", SOUND_FILE], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
            except OSError:
                pass

    def excluded(self):
        ex = self.cfg.get("excluded_apps") or []
        return bool(ex) and self.query.active_wm_class() in ex

    # --- ввод --------------------------------------------------------------
    # Наши нажатия приходят обратно через XRecord вперемешку с физическими.
    # self.expected — очередь наших событий: так мы отличаем свои от чужих.
    # self.fix — модель хвоста строки на экране на время исправления: если пользователь
    # успел нажать клавишу посреди исправления, её буква попала в середину, и после
    # исправления мы переносим её в конец (и уже в нужной раскладке).

    def _press(self, kc, press):
        if press and self.out.is_down(kc):
            # Клавиша ещё зажата пальцем (быстрый набор: следующее слово уже начато).
            # Нажатие поверх зажатой сервер отбрасывает — буква пропала бы, а мы
            # ждали бы своё событие, которого не будет. Ждём, пока её отпустят.
            if not self.out.wait_up([kc]):
                self.log("клавиша долго зажата, ввод может сбиться")
        self.out.key(kc, press)
        self.expected.append(("press" if press else "release", kc))
        self.expected_at = time.monotonic()
        self.out.sync()
        if self._delay:
            time.sleep(self._delay)

    def _tap(self, kc):
        self._press(kc, True)
        self._press(kc, False)

    def _type(self, keys):
        # Свои заглавные — правым Shift: левым пользователь сам набирает заглавные, и
        # одинаковые нажатия (наше и его) было бы не различить.
        shift_kc = self._kc.get("Shift_R") or self._kc["Shift_L"]
        # зажатый пальцем Shift сделал бы наши строчные буквы заглавными
        self.out.wait_up([self._kc[n] for n in ("Shift_L", "Shift_R") if n in self._kc])
        for kc, sh in keys:
            if sh:
                self._press(shift_kc, True)
            self._tap(kc)
            if sh:
                self._press(shift_kc, False)

    def _rewrite(self, tail, group, pieces):
        """tail: [(kc, shift, group)] — что сейчас в конце строки (будет стёрто);
        pieces: [(keys, с_пробелом)] — что напечатать вместо этого в группе group."""
        space = self._kc["space"]
        desired = []
        for keys, with_space in pieces:
            desired += list(keys)
            if with_space:
                desired.append((space, False))
        self._begin_fix(list(tail), group, desired, desired, len(tail), switch=True, carry=[])

    def _begin_fix(self, model, group, target, typed, erase, switch, carry):
        """Стереть erase знаков и напечатать typed, следя за экраном (self.fix).
        model — хвост строки на экране сейчас; target — каким он должен стать
        (если пальцы не вмешаются); carry — нажатия, набранные во время прошлых
        исправлений (попадут в текущее слово, когда всё закончится)."""
        self.fix = {"model": list(model), "group": group, "target": list(target),
                    "inj_shift": False, "intruders": [], "broken": False, "carry": carry}
        if not switch:
            for _ in range(erase):
                self._tap(self._kc["BackSpace"])
            self._type(typed)
            if not self.expected:      # исправлять нечего — экран уже такой, как нужно
                self._finish_fix()
            return
        need_switch = self.out.get_group() != group
        # Cinnamon переключает раскладку ~40 мс — делаем это параллельно со стиранием
        switcher = threading.Thread(target=self.out.request_group, args=(group,), daemon=True)
        switcher.start()
        for _ in range(erase):
            self._tap(self._kc["BackSpace"])
        switcher.join(1.0)
        if not self.out.wait_group(group):
            self.log("раскладка не переключилась вовремя")
        elif need_switch:
            # Сервер уже в новой раскладке, но программы узнают об этом чуть позже:
            # без паузы первая буква иногда печаталась ещё в старой («gривет»).
            time.sleep(LAYOUT_SETTLE)
        self._type(typed)

    def _model_ours(self, kind, kc):
        f = self.fix
        if f is None:
            return
        name = self.kc_name.get(kc, "")
        if name in SHIFT_NAMES:
            f["inj_shift"] = kind == "press"
            return
        if kind != "press":
            return
        if name == "BackSpace":
            if f["model"]:
                f["model"].pop()
        else:
            # зажатый пальцем Shift тоже действует на наши буквы
            f["model"].append((kc, f["inj_shift"] or bool(self.shift), f["group"]))

    def _model_intruder(self, kind, kc):
        """Физическое нажатие посреди нашего исправления."""
        f = self.fix
        name = self.kc_name.get(kc, "")
        if name in SHIFT_NAMES:
            (self.shift.add if kind == "press" else self.shift.discard)(kc)
            return
        if kind != "press":
            if name in MODIFIER_NAMES:
                self.mods.discard(kc)
            return
        if name == self.cfg.get("hotkey") and not self.shift:
            # второе нажатие Pause, пока печатается исправление: выполним, когда закончим
            self.pending_manual = True
            return
        if name == "space" or (self.km.is_text_key(kc) and not self.mods):
            sh = bool(self.shift)
            g = self._ev_group if self._ev_group is not None else self.out.get_group()
            f["model"].append((kc, sh, g))       # на экране — в той раскладке, что была
            f["intruders"].append((kc, sh))
        else:
            if name in MODIFIER_NAMES:
                self.mods.add(kc)
            f["broken"] = True  # Backspace, Enter, стрелки посреди исправления — не угадать

    def _finish_fix(self):
        f, self.fix = self.fix, None
        if f["broken"]:
            self.log("исправление прервано другими клавишами")
            self.pending_manual = False
            self.reset()
            return
        g = f["group"]
        carry = f["carry"] + f["intruders"]
        if not f["intruders"]:
            # всё на месте; нажатия, сделанные по ходу, — начало следующего слова
            for kc, sh in carry:
                self._text_key(kc, sh, g)
            if self.pending_manual and self.fix is None and not self.expected:
                self.pending_manual = False
                self.manual()
            return
        # Пальцы успели нажать что-то посреди исправления: эти буквы попали в середину
        # и, возможно, в старой раскладке. Ставим их в конец, в новой раскладке.
        have = [self.km.char(kc, grp, sh) for kc, sh, grp in f["model"]]
        want_keys = f["target"] + f["intruders"]
        want = [self.km.char(kc, g, sh) for kc, sh in want_keys]
        p = 0
        while p < min(len(have), len(want)) and have[p] == want[p]:
            p += 1
        self.log(f"дописываю {len(f['intruders'])} нажатий, набранных во время исправления")
        self._begin_fix(f["model"], g, want_keys, want_keys[p:], len(have) - p,
                        switch=False, carry=carry)

    def _ours(self, kind, kc):
        """True, если это событие мы сами и сгенерировали."""
        if not self.expected:
            return False
        if time.monotonic() - self.expected_at > 1.0:   # что-то потерялось — не зависаем
            self.expected.clear()
            self.fix = None
            self.pending_manual = False
            return False
        if self.expected[0] != (kind, kc):
            return False
        self.expected.popleft()
        self._model_ours(kind, kc)
        if not self.expected and self.fix is not None:
            self._finish_fix()
        return True

    # --- события -----------------------------------------------------------
    def on_event(self, kind, kc, group=None):
        self._ev_group = group
        try:
            self._on_event(kind, kc)
        except Exception as e:  # демон не должен падать из-за одного слова
            print("qwertsuken: ошибка:", repr(e), flush=True)
            self.reset()

    def _on_event(self, kind, kc):
        if self.suspended:
            self.reset()
            return
        if kind in ("press", "release"):
            if TRACE and (self.expected or self.fix):
                print(f"  ev {kind} {self.kc_name.get(kc, kc)} exp0={self.expected[0] if self.expected else None} "
                      f"n={len(self.expected)} fix={self.fix is not None}", flush=True)
            if self._ours(kind, kc):
                return
            if self.expected and self.fix is not None:
                self._model_intruder(kind, kc)
                return
        if kind == "button":
            self.reset()
            return
        name = self.kc_name.get(kc, "")

        if name in SHIFT_NAMES:
            if kind == "press":
                self.shift.add(kc)
                self.shift_clean = True
            else:
                self.shift.discard(kc)
                if self.pending_selection and not self.shift:
                    self.pending_selection = False
                    self.convert_selection()
                    return
                if self.shift_clean and self.cfg.get("double_shift") and not self.shift:
                    now = time.monotonic()
                    if now - self.last_shift_tap < DOUBLE_SHIFT_WINDOW:
                        self.last_shift_tap = 0.0
                        self.manual()
                    else:
                        self.last_shift_tap = now
            return
        self.shift_clean = False
        self.last_shift_tap = 0.0

        if name in MODIFIER_NAMES:
            (self.mods.add if kind == "press" else self.mods.discard)(kc)
            if kind == "press":
                self.reset()
            return
        if kind != "press":
            return
        if self.mods:          # Ctrl/Alt/Super + клавиша — это команда, не текст
            self.reset()
            return
        if name == self.cfg.get("hotkey"):
            if self.shift and self.cfg.get("selection_hotkey", True):
                self.pending_selection = True   # выполним, когда отпустят Shift
            else:
                self.manual()
            return
        if not self.enabled:
            return

        st = self.st
        if name == "BackSpace":
            if st.buf:
                st.buf.pop()
            elif st.words:     # стёрли пробел — продолжаем редактировать прошлое слово
                w = st.words.pop()
                st.buf, st.buf_group = list(w.keys), w.group
            return
        if name == "space":
            self.on_space()
            return
        if self.km.is_text_key(kc):
            self._text_key(kc, bool(self.shift), self._ev_group)
            return
        self.reset()           # Enter, Tab, стрелки, Esc... — слово закончилось без исправления

    def _text_key(self, kc, shift, group):
        """Учёт нажатия, которое уже на экране. group=None — спросить у сервера."""
        st = self.st
        if self.kc_name.get(kc) == "space":
            self.on_space()
            return
        if not st.buf:
            st.buf_manual = None
            st.buf_group = self.out.get_group() if group is None else group
            win = self.query.active_window()
            if win != st.win:      # другое окно — прошлые слова к этому тексту не относятся
                st.words = []
                st.win = win
        st.buf.append((kc, shift))

    def on_space(self):
        st = self.st
        if not st.buf:
            st.words = []
            return
        keys, group, manual_from = st.buf, st.buf_group, st.buf_manual
        st.buf, st.buf_manual = [], None
        if TRACE:
            print(f"  слово {self.km.render(keys, group)!r} группа {group}", flush=True)
        if self.query.active_window() != st.win:   # слово начато в другом окне
            st.words = []
            return
        if manual_from is not None:
            # слово перевели клавишей до пробела — решение уже принято человеком
            self.remove_exception(self.km.render(keys, manual_from))
            self.learn(self.km.render(keys, manual_from), self.km.lang(group))
            self.det.note_word(self.km.lang(group))
            st.words.append(Word(keys, group, True, manual_from))
            del st.words[:-5]
            return
        dec = self.det.decide(keys, group)
        if dec and self.excluded():
            dec = None
        if not dec:
            typo = self.det.fix_typo(keys, group) if self.cfg.get("spellcheck", True) else None
            if typo and not self.excluded():
                new_keys, word = typo
                self.log(f"опечатка {self.km.render(keys, group)!r} -> {word!r}")
                st.words.append(Word(new_keys, group, True, group, orig_keys=list(keys)))
                del st.words[:-5]
                self.det.note_word(self.km.lang(group))
                self.play_sound()
                sp = (self._kc["space"], False, group)
                self._rewrite([(kc, sh, group) for kc, sh in keys] + [sp], group, [(new_keys, True)])
                return
            self.det.note_word(self.det.classify(keys, group))
            st.words.append(Word(keys, group))
            del st.words[:-5]
            return
        untouched = []
        for w in reversed(st.words):
            if w.corrected:
                break
            untouched.insert(0, w)
        k = self.det.retro_count([(w.keys, w.group) for w in untouched], dec)
        prev = untouched[len(untouched) - k:] if k else []
        sp = (self._kc["space"], False)
        tail = []
        for w in prev:
            tail += [(kc, sh, w.group) for kc, sh in w.keys] + [sp + (w.group,)]
        tail += [(kc, sh, group) for kc, sh in keys] + [sp + (group,)]
        self.log(f"{self.km.render(keys, group)!r} -> {dec.word!r} ({dec.reason})"
                 + (f", и ещё {k} слов(а) до него" if k else ""))
        for w in prev:
            w.corrected, w.orig_group, w.group = True, w.group, dec.group
        fixed = self._typo_in_new_layout(keys, dec)
        st.words.append(Word(fixed, dec.group, True, group, retro=len(prev),
                             orig_keys=list(keys) if fixed is not keys else None))
        del st.words[:-5]
        self.det.note_word(dec.lang)
        self.play_sound()
        self._rewrite(tail, dec.group, [(w.keys, True) for w in prev] + [(fixed, True)])

    def _typo_in_new_layout(self, keys, dec):
        """«ghdbtn» → не «првиет», а «привет»: слово не из словаря — ищем опечатку."""
        if not self.cfg.get("spellcheck", True) or not dec.reason.startswith("биграммы"):
            return keys
        t = self.det.fix_typo(keys, dec.group)
        if t:
            self.log(f"и опечатка: {dec.word!r} -> {t[1]!r}")
            return t[0]
        return keys

    def manual(self):
        """Pause / двойной Shift: исправить слово или отменить исправление.

        Работает сколько угодно раз подряд: каждое нажатие переключает слово туда-обратно."""
        st = self.st
        if self.fix is not None:
            self.pending_manual = True      # ещё печатаем прошлое исправление
            return
        if st.buf:
            target = self.det.other_lang(self.km.lang(st.buf_group))
            g = self.km.group_for(target) if target else None
            if g is None:
                return
            self.log("вручную (текущее слово) ->", target)
            keys, old = list(st.buf), st.buf_group
            if st.buf_manual is None:
                st.buf_manual = old
            elif st.buf_manual == g:
                st.buf_manual = None        # вернули как было — пусть решает автомат
            st.buf_group = g
            self._rewrite([(kc, sh, old) for kc, sh in keys], g, [(keys, False)])
            return
        if st.words:
            space = self._kc["space"]
            w = st.words[-1]
            if w.corrected:
                # отмена: вернуть как было набрано (и слова, исправленные вместе с этим)
                batch = [w]
                prev = st.words[-1 - w.retro:-1] if w.retro else []
                if prev and len(prev) == w.retro and all(
                        p.corrected and p.group == w.group and p.orig_group == w.orig_group for p in prev):
                    batch = prev + [w]
                g = w.orig_group
                orig = w.orig_keys or w.keys
                self.add_exception(self.km.render(orig, g))
                self.learn(self.km.render(orig, g), None)
                self.log("отмена исправления, слово запомнено как исключение")
                tail, pieces = [], []
                for x in batch:
                    tail += [(kc, sh, x.group) for kc, sh in x.keys] + [(space, False, x.group)]
                    x.keys = x.orig_keys or x.keys
                    pieces.append((x.keys, True))
                    x.corrected, x.group, x.orig_keys, x.retro = False, g, None, 0
                self.det.note_word(self.km.lang(g))
                self._rewrite(tail, g, pieces)
                return
            target = self.det.other_lang(self.km.lang(w.group))
            g = self.km.group_for(target) if target else None
            if g is None:
                return
            self.log("вручную (последнее слово) ->", target, "— запомнено")
            self.remove_exception(self.km.render(w.keys, w.group))
            self.learn(self.km.render(w.keys, w.group), target)
            old = w.group
            w.corrected, w.orig_group, w.group, w.retro = True, old, g, 0
            self.det.note_word(target)
            tail = [(kc, sh, old) for kc, sh in w.keys] + [(space, False, old)]
            self._rewrite(tail, g, [(w.keys, True)])
            return
        # слова нет — просто переключить раскладку
        cur = self.km.lang(self.out.get_group())
        target = self.det.other_lang(cur)
        g = self.km.group_for(target) if target else None
        if g is not None:
            self.out.set_group(g)

    def convert_selection(self):
        """Shift+Pause: перевести выделенный текст в другую раскладку."""
        text = self.query.selection_text()
        if not text or len(text) > 5000:
            self.log("выделение пустое или слишком длинное")
            return
        res = self.det.convert_text(text)
        if not res:
            self.log("в выделении есть символы, которых нет на клавиатуре")
            return
        keys, group, new = res
        self.log(f"выделение ({len(text)} симв.) -> {self.km.lang(group)}")
        keys = [(self._kc["Return"], False) if kc == "Return" else (kc, sh) for kc, sh in keys]
        self.reset()
        self.out.set_group(group)
        self._type(keys)     # набор поверх выделения заменяет его

    # --- запуск ------------------------------------------------------------
    def start(self):
        t = threading.Thread(target=self.recorder.run, name="xrecord", daemon=True)
        t.start()
        return t

    def stop(self):
        self.recorder.stop()
