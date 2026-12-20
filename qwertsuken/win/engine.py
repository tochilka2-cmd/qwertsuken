"""Переключатель для Windows: копит нажатия слова, на пробеле решает и исправляет.

Отличия от Linux-версии:
- исправленное слово вводится символами Unicode, поэтому не важно, успело ли окно
  переключить раскладку;
- пока идёт исправление, новые нажатия пальцев задерживаются (перехватчик их
  проглатывает) и потом отдаются заново в том же порядке — ничего не перемешивается.
"""
import queue
import threading
import time
from dataclasses import dataclass, field

from .. import store
from ..detector import Detector
from ..dicts import load_dictionaries
from . import api
from .keymap import WinKeymap

DOUBLE_SHIFT_WINDOW = 0.4
BUSY_LIMIT = 0.8         # с: дольше задерживать нажатия нельзя — отдаём как есть
FORCED_GROUP_TIME = 1.0  # с: после переключения окно может ещё сообщать старую раскладку


@dataclass
class Word:
    keys: list
    group: int
    corrected: bool = False
    orig_group: int = None
    orig_keys: list = None        # нажатия до исправления опечатки
    retro: int = 0                # сколько предыдущих слов исправлено вместе с этим


@dataclass
class State:
    buf: list = field(default_factory=list)     # [(scan, shift)]
    buf_group: int = 0
    buf_manual: int = None        # текущее слово переведено вручную из этой группы
    words: list = field(default_factory=list)
    win: int = 0


def parse_accel(accel):
    """'<Super><Shift>v' -> (MOD_*, VK) для RegisterHotKey; (0, 0) — не разобрать."""
    mods, rest = 0, accel or ""
    names = {"control": api.MOD_CONTROL, "ctrl": api.MOD_CONTROL, "primary": api.MOD_CONTROL,
             "alt": api.MOD_ALT, "mod1": api.MOD_ALT, "shift": api.MOD_SHIFT,
             "super": api.MOD_WIN, "mod4": api.MOD_WIN, "meta": api.MOD_WIN}
    while rest.startswith("<") and ">" in rest:
        name, rest = rest[1:rest.index(">")].lower(), rest[rest.index(">") + 1:]
        mods |= names.get(name, 0)
    key = rest.strip()
    if len(key) == 1 and key.isalnum():
        return mods, ord(key.upper())
    return mods, api.VK_NAMES.get(key, 0)


def accel_label(accel):
    mods, vk = parse_accel(accel)
    parts = [n for m, n in ((api.MOD_CONTROL, "Ctrl"), (api.MOD_ALT, "Alt"),
                            (api.MOD_SHIFT, "Shift"), (api.MOD_WIN, "Win")) if mods & m]
    key = chr(vk) if 0x30 <= vk <= 0x5A else api.NAME_OF_VK.get(vk, "?")
    return "+".join(parts + [key])


class WinSwitcher:
    HOTKEY_CLIP = 1

    def __init__(self, debug=False):
        self.debug = debug
        self.cfg = store.load_config()
        self.enabled = bool(self.cfg.get("enabled", True))
        self.km = WinKeymap()
        self.all_dicts = load_dictionaries(["en", "ru", "uk"])
        self.dicts = self._enabled_dicts()
        self.det = Detector(self.km, self.dicts, store.load_exceptions(), store.load_learned())
        self.st = State()
        self.listeners = []
        self.option_listeners = []
        self.on_clip_hotkey = None        # задаёт окно истории буфера
        self.clip = None
        self.q = queue.Queue()
        self.lock = threading.Lock()
        self.busy = False                 # идёт решение/исправление — нажатия задерживаем
        self.busy_since = 0.0
        self.pending = []                 # задержанные нажатия
        self.replaying = 0                # сколько отданных заново ещё не вернулось
        self.window_ok = True             # в активное окно можно вводить (не «от администратора»)
        self.shift, self.mods = set(), set()
        self.shift_clean = False
        self.last_shift_tap = 0.0
        self.pending_selection = False
        self.forced = None                # (группа, до какого времени)
        self.clip_ignore_until = 0.0
        self.suspended = False            # окно настроек ловит клавишу — ничего не делаем
        self.hook = api.HookThread(self._hook_key, self._hook_click, self._hook_hotkey)
        self.log(f"раскладки: {', '.join(self.km.layouts) or 'нет'}; словари: {', '.join(sorted(self.dicts))}")

    # --- общее с Linux-версией ----------------------------------------------
    def log(self, *a):
        print("qwertsuken:", *a, flush=True)

    def _enabled_dicts(self):
        langs = self.cfg.get("languages") or list(self.all_dicts)
        return {l: d for l, d in self.all_dicts.items() if l in langs}

    def _notify(self):
        for cb in self.listeners:
            cb()

    def set_option(self, key, value):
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
        elif key in ("clip_hotkey", "clip_history"):
            self.bind_clip_hotkey()
        for cb in self.option_listeners:
            cb(key, value)
        self._notify()

    def set_enabled(self, value):
        self.set_option("enabled", bool(value))

    def reset(self):
        self.st.buf = []
        self.st.buf_manual = None
        self.st.words = []

    def _wlog(self, *a):
        """Сообщение со словами — только в режиме отладки или если включено в настройках."""
        if self.debug or self.cfg.get("log_words"):
            self.log(*a)

    def add_exception(self, text):
        self.det.exceptions.add(text.lower())
        store.save_exceptions(self.det.exceptions)

    def remove_exception(self, text):
        self.det.exceptions.discard(text.lower())
        store.save_exceptions(self.det.exceptions)

    def learn(self, text, lang):
        text = text.lower()
        if lang:
            self.det.learned[text] = lang
        elif self.det.learned.pop(text, None) is None:
            return
        store.save_learned(self.det.learned)

    def typed_form(self, word, lang):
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

    def play_sound(self):
        if self.cfg.get("sound"):
            import winsound
            threading.Thread(target=winsound.Beep, args=(1400, 25), daemon=True).start()

    def excluded(self):
        ex = [e.lower() for e in (self.cfg.get("excluded_apps") or [])]
        return bool(ex) and api.window_exe() in ex

    def hotkey_vk(self):
        return api.VK_NAMES.get(self.cfg.get("hotkey") or "Pause", api.VK_PAUSE)

    # --- сочетание для истории буфера --------------------------------------------
    def bind_clip_hotkey(self):
        if not self.hook.tid:
            return False
        if not self.cfg.get("clip_history", True):
            self.hook.unregister_hotkey(self.HOTKEY_CLIP)
            return True
        mods, vk = parse_accel(self.cfg.get("clip_hotkey"))
        ok = self.hook.register_hotkey(self.HOTKEY_CLIP, mods, vk)
        if not ok:
            self.log(f"сочетание {accel_label(self.cfg.get('clip_hotkey'))} занято другой программой")
        return ok

    CLIP_FALLBACKS = ("<Control><Alt>v", "<Control><Shift><Alt>v", "<Control><Alt>h", "<Super><Alt>v")

    def bind_clip_hotkey_or_fallback(self):
        """При запуске: если сочетание занято, взять первое свободное из запасных и сохранить."""
        if self.bind_clip_hotkey() or not self.cfg.get("clip_history", True):
            return
        for accel in self.CLIP_FALLBACKS:
            if accel == self.cfg.get("clip_hotkey"):
                continue
            self.cfg["clip_hotkey"] = accel
            if self.bind_clip_hotkey():
                store.save_config(self.cfg)
                self.log(f"история буфера — по {accel_label(accel)}")
                return

    # --- перехватчик (поток перехвата: быстро!) --------------------------------------
    def _hook_key(self, ev):
        if ev.extra == api.OURS or self.suspended:
            return False
        is_hotkey = ev.vk == self.hotkey_vk()
        with self.lock:
            if self.busy and ev.extra != api.REPLAY:
                self.pending.append(ev)
                return True
            # нажатия, на которых может начаться исправление: дальше пальцы ждут
            if self.window_ok and ((ev.down and ev.vk in (api.VK_SPACE,) and self.enabled)
                                   or (ev.down and is_hotkey) or (not ev.down and ev.vk in api.SHIFT_VKS)):
                self.busy, self.busy_since = True, time.monotonic()
        self.q.put(ev)
        return is_hotkey            # саму клавишу исправления программам не отдаём

    def _hook_click(self):
        self.q.put("click")

    def _hook_hotkey(self, hid):
        if hid == self.HOTKEY_CLIP and self.on_clip_hotkey:
            self.on_clip_hotkey()

    # --- рабочий поток -----------------------------------------------------------
    def start(self):
        self.hook.start()
        self.bind_clip_hotkey_or_fallback()
        t = threading.Thread(target=self._worker, name="engine", daemon=True)
        t.start()
        return t

    def stop(self):
        self.hook.stop()
        self.q.put(None)

    def _worker(self):
        last_win = None
        while True:
            try:
                ev = self.q.get(timeout=0.1)
            except queue.Empty:
                ev = False
            if ev is None:
                return
            win = api.foreground()
            if win != last_win:
                last_win = win
                self.window_ok = not _is_elevated_window(win)
            if ev == "click":
                self.reset()
            elif ev:
                try:
                    self._on_event(ev)
                except Exception as e:
                    self.log("ошибка:", repr(e))
                    self.reset()
                if ev.extra == api.REPLAY:
                    self.replaying = max(0, self.replaying - 1)
            self._release()

    def _release(self):
        """Отдать задержанные нажатия; снять задержку, когда всё вернулось."""
        with self.lock:
            if not self.busy:
                return
            stuck = time.monotonic() - self.busy_since > BUSY_LIMIT
            if self.replaying and not stuck:
                return
            if not self.q.empty() and not stuck:
                return
            batch, self.pending = self.pending, []
            if not batch:
                self.busy = False
                self.replaying = 0
                return
            self.replaying = len(batch)
            self.busy_since = time.monotonic()
        if stuck:
            self.log("исправление затянулось — отдаю нажатия как есть")
        api.send(api.replay_events(batch))

    # --- логика слов ----------------------------------------------------------------
    def _group(self, hkl):
        g = self.km.group_of(hkl)
        if self.forced:
            fg, until = self.forced
            if time.monotonic() > until or g == fg:
                self.forced = None
            else:
                return fg
        return g

    def _on_event(self, ev):
        vk = ev.vk
        if vk in api.SHIFT_VKS:
            if ev.down:
                self.shift.add(vk)
                self.shift_clean = True
            else:
                self.shift.discard(vk)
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
        if vk in api.MOD_VKS:
            (self.mods.add if ev.down else self.mods.discard)(vk)
            if ev.down:
                self.reset()
            return
        if not ev.down:
            return
        if self.mods:
            self.reset()
            return
        if vk == self.hotkey_vk():
            if self.shift and self.cfg.get("selection_hotkey", True):
                self.pending_selection = True
            else:
                self.manual()
            return
        if not self.enabled or not self.window_ok:
            return
        st = self.st
        if vk == api.VK_BACK:
            if st.buf:
                st.buf.pop()
            elif st.words:
                w = st.words.pop()
                st.buf, st.buf_group = list(w.keys), w.group
            return
        if vk == api.VK_SPACE:
            self.on_space()
            return
        g = self._group(ev.hkl)
        if ev.scan and g is not None and self.km.is_text_key(ev.scan) and self.km.char(ev.scan, g):
            if not st.buf:
                st.buf_group = g
                st.buf_manual = None
                win = api.foreground()
                if win != st.win:
                    st.words = []
                    st.win = win
            st.buf.append((ev.scan, bool(self.shift)))
            return
        self.reset()

    def _rewrite(self, erase, text, group):
        """Стереть erase знаков, ввести text и переключить окно на раскладку group."""
        events = []
        for _ in range(erase):
            events += api.vk_events(api.VK_BACK)
        events += api.text_events(text)
        api.send(events)
        if group is not None and 0 <= group < len(self.km.hkls):
            api.request_hkl(self.km.hkls[group])
            self.forced = (group, time.monotonic() + FORCED_GROUP_TIME)

    def on_space(self):
        st = self.st
        if not st.buf:
            st.words = []
            return
        keys, group, manual_from = st.buf, st.buf_group, st.buf_manual
        st.buf, st.buf_manual = [], None
        if api.foreground() != st.win:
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
                self._wlog(f"опечатка {self.km.render(keys, group)!r} -> {word!r}")
                st.words.append(Word(new_keys, group, True, group, orig_keys=list(keys)))
                del st.words[:-5]
                self.det.note_word(self.km.lang(group))
                self.play_sound()
                self._rewrite(len(keys) + 1, word + " ", None)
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
        erase = sum(len(w.keys) + 1 for w in prev) + len(keys) + 1
        fixed = keys
        if self.cfg.get("spellcheck", True) and dec.reason.startswith("биграммы"):
            t = self.det.fix_typo(keys, dec.group)     # «ghdbtn» → не «првиет», а «привет»
            if t:
                fixed = t[0]
        text = "".join(self.km.render(w.keys, dec.group) + " " for w in prev) + \
            self.km.render(fixed, dec.group) + " "
        self._wlog(f"{self.km.render(keys, group)!r} -> {dec.word!r} ({dec.reason})"
                   + (f", и ещё {k} слов(а) до него" if k else ""))
        for w in prev:
            w.corrected, w.orig_group, w.group = True, w.group, dec.group
        st.words.append(Word(fixed, dec.group, True, group, retro=len(prev),
                             orig_keys=list(keys) if fixed is not keys else None))
        del st.words[:-5]
        self.det.note_word(dec.lang)
        self.play_sound()
        self._rewrite(erase, text, dec.group)

    def manual(self):
        """Клавиша исправления: перевести слово или отменить исправление.
        Работает сколько угодно раз подряд — слово переключается туда-обратно."""
        st = self.st
        if st.buf:
            target = self.det.other_lang(self.km.lang(st.buf_group))
            g = self.km.group_for(target) if target else None
            if g is None:
                return
            keys = list(st.buf)
            if st.buf_manual is None:
                st.buf_manual = st.buf_group
            elif st.buf_manual == g:
                st.buf_manual = None        # вернули как было — пусть решает автомат
            st.buf_group = g
            self._wlog("вручную (текущее слово) ->", target)
            self._rewrite(len(keys), self.km.render(keys, g), g)
            return
        if st.words:
            w = st.words[-1]
            if w.corrected:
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
                erase = sum(len(x.keys) + 1 for x in batch)
                for x in batch:
                    x.keys = x.orig_keys or x.keys
                    x.corrected, x.group, x.orig_keys, x.retro = False, g, None, 0
                self.det.note_word(self.km.lang(g))
                self._rewrite(erase, "".join(self.km.render(x.keys, g) + " " for x in batch), g)
                return
            target = self.det.other_lang(self.km.lang(w.group))
            g = self.km.group_for(target) if target else None
            if g is None:
                return
            self.remove_exception(self.km.render(w.keys, w.group))
            self.learn(self.km.render(w.keys, w.group), target)
            self._wlog("вручную (последнее слово) ->", target, "— запомнено")
            w.corrected, w.orig_group, w.group, w.retro = True, w.group, g, 0
            self.det.note_word(target)
            self._rewrite(len(w.keys) + 1, self.km.render(w.keys, g) + " ", g)
            return
        # слова нет — просто переключить раскладку
        cur = self.km.lang(self.km.group_of(api.window_hkl()))
        target = self.det.other_lang(cur)
        g = self.km.group_for(target) if target else None
        if g is not None:
            api.request_hkl(self.km.hkls[g])

    def convert_selection(self):
        """Shift + клавиша исправления: перевести выделенный текст (через буфер обмена)."""
        old = api.clipboard_text()
        seq = api.clipboard_seq()
        self.clip_ignore_until = time.monotonic() + 2.0
        api.send(api.vk_events(api.VK_LCONTROL, up=False) + api.vk_events(api.VK_C)
                 + api.vk_events(api.VK_LCONTROL, down=False))
        deadline = time.monotonic() + 0.5
        while api.clipboard_seq() == seq and time.monotonic() < deadline:
            time.sleep(0.01)
        text = api.clipboard_text() if api.clipboard_seq() != seq else None
        if not text or len(text) > 5000:
            self.log("выделение пустое или слишком длинное")
            return
        res = self.det.convert_text(text)
        if not res:
            self.log("в выделении есть символы, которых нет на клавиатуре")
            return
        _keys, group, new = res
        self.reset()
        self._rewrite(0, new, group)      # набор поверх выделения заменяет его
        if old is not None:
            time.sleep(0.2)
            api.set_clipboard_text(old)

    def paste_text(self, text, hwnd):
        """Для истории буфера: положить text в буфер и вставить в окно hwnd."""
        self.clip_ignore_until = time.monotonic() + 1.0
        api.set_clipboard_text(text)
        if hwnd:
            api.user32.SetForegroundWindow(hwnd)
        time.sleep(0.12)
        api.send(api.vk_events(api.VK_LCONTROL, up=False) + api.vk_events(api.VK_V)
                 + api.vk_events(api.VK_LCONTROL, down=False))
        self.reset()


def _is_elevated_window(hwnd):
    """Окно программы, запущенной от администратора (туда наш ввод не пройдёт)."""
    import ctypes
    from ctypes import wintypes as W
    try:
        pid = W.DWORD()
        api.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        h = api.kernel32.OpenProcess(0x1000, False, pid.value)
        if not h:
            return True
        try:
            advapi = ctypes.WinDLL("advapi32", use_last_error=True)
            tok = W.HANDLE()
            if not advapi.OpenProcessToken(h, 0x0008, ctypes.byref(tok)):   # TOKEN_QUERY
                return True
            try:
                elev, size = W.DWORD(), W.DWORD()
                ok = advapi.GetTokenInformation(tok, 20, ctypes.byref(elev), 4, ctypes.byref(size))
                return bool(ok and elev.value) and not _self_elevated()
            finally:
                api.kernel32.CloseHandle(tok)
        finally:
            api.kernel32.CloseHandle(h)
    except Exception:
        return False


_SELF_ELEVATED = None


def _self_elevated():
    global _SELF_ELEVATED
    if _SELF_ELEVATED is None:
        import ctypes
        try:
            _SELF_ELEVATED = bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            _SELF_ELEVATED = False
    return _SELF_ELEVATED
