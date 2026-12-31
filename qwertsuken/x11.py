"""X11: чтение нажатий (XRecord), ввод нажатий (XTest), группа раскладки (XKB). Root не нужен."""
import ctypes
import ctypes.util
import os
import threading
import time

from Xlib import X, display
from Xlib.ext import record
from Xlib.protocol import rq

_x11 = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
_xtst = ctypes.CDLL(ctypes.util.find_library("Xtst") or "libXtst.so.6")

_x11.XInitThreads()
_x11.XOpenDisplay.restype = ctypes.c_void_p
_x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
_x11.XFlush.argtypes = [ctypes.c_void_p]
_x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
_x11.XkbLockGroup.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint]
_x11.XkbGetState.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p]
_x11.XQueryKeymap.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
_x11.XkbSelectEventDetails.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint,
                                       ctypes.c_ulong, ctypes.c_ulong]
_x11.XConnectionNumber.argtypes = [ctypes.c_void_p]
_x11.XPending.argtypes = [ctypes.c_void_p]
_x11.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
_xtst.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]

XKB_USE_CORE_KBD = 0x100


class _XkbState(ctypes.Structure):
    _fields_ = [("group", ctypes.c_ubyte), ("locked_group", ctypes.c_ubyte),
                ("base_group", ctypes.c_ushort), ("latched_group", ctypes.c_short),
                ("mods", ctypes.c_ubyte), ("base_mods", ctypes.c_ubyte),
                ("latched_mods", ctypes.c_ubyte), ("locked_mods", ctypes.c_ubyte),
                ("compat_state", ctypes.c_ubyte), ("grab_mods", ctypes.c_ubyte),
                ("compat_grab_mods", ctypes.c_ubyte), ("lookup_mods", ctypes.c_ubyte),
                ("compat_lookup_mods", ctypes.c_ubyte), ("ptr_buttons", ctypes.c_ushort)]


class Output:
    """Отдельное соединение для ввода: смена группы и фальшивые нажатия идут
    по одному соединению, поэтому сервер выполняет их строго по порядку."""

    def __init__(self):
        self.dpy = _x11.XOpenDisplay(None)
        if not self.dpy:
            raise RuntimeError("Не удалось открыть X-дисплей (нужен X11, не Wayland)")
        self.lock = threading.Lock()
        self.backend = None

    def set_backend(self, backend):
        """backend(group) -> bool: переключить «по-честному» через окружение рабочего стола."""
        self.backend = backend

    def get_group(self):
        st = _XkbState()
        _x11.XkbGetState(self.dpy, XKB_USE_CORE_KBD, ctypes.byref(st))
        return st.group

    def request_group(self, group):
        """Попросить переключить группу (не ждёт применения)."""
        if self.backend and self.backend(group):
            return
        _x11.XkbLockGroup(self.dpy, XKB_USE_CORE_KBD, group)
        self.sync()

    def wait_group(self, group, wait=0.25):
        deadline = time.monotonic() + wait
        while True:
            if self.get_group() == group:
                return True
            if time.monotonic() > deadline:
                return False
            time.sleep(0.003)

    def set_group(self, group, wait=0.25):
        """Включить группу и дождаться, пока сервер её применит."""
        if self.get_group() == group:
            return True
        self.request_group(group)
        return self.wait_group(group, wait)

    def down_keys(self):
        """Коды клавиш, зажатых сейчас (по данным сервера)."""
        buf = ctypes.create_string_buffer(32)
        _x11.XQueryKeymap(self.dpy, buf)
        return {i * 8 + b for i, byte in enumerate(buf.raw) for b in range(8) if byte >> b & 1}

    def is_down(self, keycode):
        return keycode in self.down_keys()

    def wait_up(self, keycodes, wait=0.4):
        """Дождаться, пока клавиши отпустят. False — не дождались."""
        deadline = time.monotonic() + wait
        while any(self.is_down(kc) for kc in keycodes):
            if time.monotonic() > deadline:
                return False
            time.sleep(0.003)
        return True

    def key(self, keycode, press):
        _xtst.XTestFakeKeyEvent(self.dpy, keycode, 1 if press else 0, 0)

    def tap(self, keycode):
        self.key(keycode, True)
        self.key(keycode, False)

    def sync(self):
        _x11.XSync(self.dpy, 0)


class GroupWatcher:
    """Сообщает о смене раскладки: on_change(группа) в потоке GLib. Сигнал шлёт X-сервер."""

    def __init__(self, on_change):
        from gi.repository import GLib
        self.on_change = on_change
        self.dpy = _x11.XOpenDisplay(None)
        if not self.dpy:
            raise RuntimeError("нет X-дисплея")
        state_notify, group_mask = 2, 1 << 4      # XkbStateNotify, XkbGroupStateMask
        _x11.XkbSelectEventDetails(self.dpy, XKB_USE_CORE_KBD, state_notify, group_mask, group_mask)
        _x11.XFlush(self.dpy)
        self.group = self._read()
        GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, _x11.XConnectionNumber(self.dpy),
                              GLib.IOCondition.IN, self._ready)

    def _read(self):
        st = _XkbState()
        _x11.XkbGetState(self.dpy, XKB_USE_CORE_KBD, ctypes.byref(st))
        return st.group

    def _ready(self, *_):
        buf = ctypes.create_string_buffer(24 * ctypes.sizeof(ctypes.c_long))     # XEvent
        while _x11.XPending(self.dpy):
            _x11.XNextEvent(self.dpy, buf)
        # ответ XkbGetState мог принести с собой новые события — дочитываем до пустой очереди
        while True:
            group = self._read()
            if not _x11.XPending(self.dpy):
                break
            _x11.XNextEvent(self.dpy, buf)
        if group != self.group:
            self.group = group
            self.on_change(group)
        return True


class Query:
    """Соединение для чтения свойств окон и раскладки."""

    def __init__(self):
        self.d = display.Display()
        self.root = self.d.screen().root
        self._active = self.d.intern_atom("_NET_ACTIVE_WINDOW")
        self._rules = self.d.intern_atom("_XKB_RULES_NAMES")
        self._sel_win = None

    def xkb_names(self):
        """(rules, model, layout, variant, options) как у X-сервера."""
        p = self.root.get_full_property(self._rules, X.AnyPropertyType)
        parts = p.value.split(b"\0") if p else []
        parts = [x.decode() for x in parts] + [""] * 5
        return tuple(parts[:5])

    def active_window(self):
        try:
            p = self.root.get_full_property(self._active, X.AnyPropertyType)
            return int(p.value[0]) if p and len(p.value) else 0
        except Exception:
            return 0

    def active_wm_class(self):
        try:
            wid = self.active_window()
            if not wid:
                return ""
            cls = self.d.create_resource_object("window", wid).get_wm_class()
            return (cls[1] if cls else "") or ""
        except Exception:
            return ""

    def selection_text(self, timeout=0.5):
        """Текст выделения (PRIMARY) или None."""
        d = self.d
        if self._sel_win is None:
            self._sel_win = self.root.create_window(0, 0, 1, 1, 0, X.CopyFromParent)
        prop = d.intern_atom("QWERTSUKEN_SEL")
        d.flush()
        self._sel_win.convert_selection(d.intern_atom("PRIMARY"), d.intern_atom("UTF8_STRING"),
                                        prop, X.CurrentTime)
        d.flush()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            while d.pending_events():
                ev = d.next_event()
                if ev.type == X.SelectionNotify and ev.requestor.id == self._sel_win.id:
                    if ev.property == X.NONE:
                        return None
                    p = self._sel_win.get_full_property(prop, X.AnyPropertyType)
                    self._sel_win.delete_property(prop)
                    if not p:
                        return None
                    v = p.value
                    return v.decode("utf-8", "replace") if isinstance(v, bytes) else str(v)
            time.sleep(0.005)
        return None


class Recorder:
    """Слушает все нажатия клавиш и кнопок мыши через расширение RECORD."""

    def __init__(self, on_event):
        self.on_event = on_event  # on_event(kind, keycode), kind: 'press'|'release'|'button'
        self.ctl = display.Display()
        self.rec = display.Display()
        self.ctx = None

    def run(self):
        if not self.rec.has_extension("RECORD"):
            raise RuntimeError("В X-сервере нет расширения RECORD")
        self.ctx = self.rec.record_create_context(0, [record.AllClients], [{
            "core_requests": (0, 0), "core_replies": (0, 0),
            "ext_requests": (0, 0, 0, 0), "ext_replies": (0, 0, 0, 0),
            "delivered_events": (0, 0),
            "device_events": (X.KeyPress, X.ButtonPress),
            "errors": (0, 0), "client_started": False, "client_died": False}])
        self.rec.record_enable_context(self.ctx, self._cb)
        self.rec.record_free_context(self.ctx)

    def stop(self):
        if self.ctx is not None:
            self.ctl.record_disable_context(self.ctx)
            self.ctl.flush()

    def _cb(self, reply):
        if reply.category != record.FromServer or reply.client_swapped or not reply.data:
            return
        data = reply.data
        while data:
            ev, data = rq.EventField(None).parse_binary_value(data, self.rec.display, None, None)
            # в state сервер кладёт и раскладку (группу XKB) на момент нажатия
            if ev.type == X.KeyPress:
                self.on_event("press", ev.detail, (ev.state >> 13) & 3)
            elif ev.type == X.KeyRelease:
                self.on_event("release", ev.detail, (ev.state >> 13) & 3)
            elif ev.type == X.ButtonPress:
                self.on_event("button", ev.detail)


class CinnamonLayouts:
    """Cinnamon (и IBus под ним) возвращает назад группу, включённую мимо него.
    Поэтому переключаем его собственным методом ActivateInputSourceIndex."""

    def __init__(self, layouts):
        from gi.repository import Gio, GLib
        self._GLib = GLib
        self.proxy = Gio.DBusProxy.new_for_bus_sync(
            Gio.BusType.SESSION, Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES, None,
            "org.Cinnamon", "/org/Cinnamon", "org.Cinnamon", None)
        sources = self.proxy.call_sync("GetInputSources", None, 0, 500, None).unpack()[0]
        by_layout = {}
        for src in sources:
            # (type, id, index, name, ..., layout, ...)
            if src[0] == "xkb":
                by_layout.setdefault(src[1].split("+")[0], src[2])
        self.index = {g: by_layout[lay] for g, lay in enumerate(layouts) if lay in by_layout}

    def __call__(self, group):
        i = self.index.get(group)
        if i is None:
            return False
        try:
            self.proxy.call_sync("ActivateInputSourceIndex", self._GLib.Variant("(i)", (i,)),
                                 0, 500, None)
            return True
        except Exception:
            return False

    @staticmethod
    def available():
        return "cinnamon" in os.environ.get("XDG_CURRENT_DESKTOP", "").lower()


class WindowTools:
    """Работа с окнами для окна настроек (своё соединение — вызывать из одного потока)."""

    def __init__(self):
        self.d = display.Display()
        self.root = self.d.screen().root

    def _wm_class(self, win):
        try:
            cls = win.get_wm_class()
            return cls[1] if cls else None
        except Exception:
            return None

    def _client_class(self, win, depth=0):
        """WM_CLASS окна или его потомков (оконный менеджер оборачивает окна в рамки)."""
        c = self._wm_class(win)
        if c or depth > 3:
            return c
        try:
            children = win.query_tree().children
        except Exception:
            return None
        for ch in children:
            c = self._client_class(ch, depth + 1)
            if c:
                return c
        return None

    def active_class(self):
        try:
            p = self.root.get_full_property(self.d.intern_atom("_NET_ACTIVE_WINDOW"), X.AnyPropertyType)
            if not p or not len(p.value) or not p.value[0]:
                return ""
            return self._wm_class(self.d.create_resource_object("window", p.value[0])) or ""
        except Exception:
            return ""

    def open_windows(self):
        """[(wm_class, заголовок)] открытых окон."""
        out, seen = [], set()
        try:
            p = self.root.get_full_property(self.d.intern_atom("_NET_CLIENT_LIST"), X.AnyPropertyType)
            ids = list(p.value) if p else []
        except Exception:
            ids = []
        name_atom = self.d.intern_atom("_NET_WM_NAME")
        for wid in ids:
            w = self.d.create_resource_object("window", wid)
            c = self._wm_class(w)
            if not c or c in seen:
                continue
            seen.add(c)
            try:
                t = w.get_full_property(name_atom, X.AnyPropertyType)
                title = t.value.decode("utf-8", "replace") if t and isinstance(t.value, bytes) else ""
            except Exception:
                title = ""
            out.append((c, title))
        return sorted(out, key=lambda x: x[0].lower())

    def pick_window(self, timeout=20):
        """Ждёт клика по окну (Esc или правая кнопка — отмена). Возвращает WM_CLASS или None."""
        font = self.d.open_font("cursor")
        cursor = font.create_glyph_cursor(font, 34, 35, (0, 0, 0), (65535, 65535, 65535))
        r = self.root.grab_pointer(False, X.ButtonPressMask, X.GrabModeAsync, X.GrabModeAsync,
                                   X.NONE, cursor, X.CurrentTime)
        if r != X.GrabSuccess:
            return None
        self.root.grab_keyboard(False, X.GrabModeAsync, X.GrabModeAsync, X.CurrentTime)
        result = None
        deadline = time.monotonic() + timeout
        try:
            while time.monotonic() < deadline:
                if not self.d.pending_events():
                    time.sleep(0.02)
                    continue
                ev = self.d.next_event()
                if ev.type == X.KeyPress:
                    break                      # любая клавиша — отмена
                if ev.type == X.ButtonPress:
                    if ev.detail == 1 and ev.child:
                        result = self._client_class(ev.child)
                    break
        finally:
            self.d.ungrab_pointer(X.CurrentTime)
            self.d.ungrab_keyboard(X.CurrentTime)
            self.d.flush()
        return result


class IBusGuard:
    """Cinnamon 6 при входе сам запускает ibus-daemon (даже при im-config none).
    IBus обрабатывает нажатия в программах асинхронно и переставляет буквы
    исправления. Если в нём только раскладки xkb (нет китайского, японского…),
    он не нужен — останавливаем. Следим всё время: Cinnamon запускает IBus снова
    каждый раз, когда перезапускается сам."""

    @staticmethod
    def only_xkb():
        import subprocess
        try:
            out = subprocess.run(["gsettings", "get", "org.freedesktop.ibus.general", "preload-engines"],
                                 capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return False
        import ast
        try:
            engines = ast.literal_eval(out.strip().replace("@as ", ""))
        except (ValueError, SyntaxError):
            return False
        return all(str(e).startswith("xkb:") for e in engines)

    @staticmethod
    def running():
        import subprocess
        return subprocess.run(["pgrep", "-u", str(os.getuid()), "-x", "ibus-daemon"],
                              capture_output=True).returncode == 0

    @classmethod
    def _step(cls, enabled, log):
        import subprocess
        if enabled() and cls.running() and cls.only_xkb():
            subprocess.run(["ibus", "exit"], capture_output=True, timeout=10)
            log("IBus остановлен: он переставляет буквы при исправлении")

    @classmethod
    def watch(cls, enabled, log):
        """В отдельном потоке: пока enabled() — останавливать ibus-daemon."""
        import subprocess

        def loop():
            start = time.monotonic()
            while True:
                try:
                    cls._step(enabled, log)
                except (OSError, subprocess.SubprocessError) as e:
                    log(f"не удалось остановить IBus: {e!r}")
                # сразу после входа — чаще, потом достаточно изредка
                time.sleep(3 if time.monotonic() - start < 90 else 10)
        threading.Thread(target=loop, name="ibus-guard", daemon=True).start()
