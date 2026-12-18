"""Тонкая обёртка над WinAPI (ctypes): перехват клавиш, SendInput, раскладки, буфер обмена."""
import ctypes
import threading
import time
from ctypes import wintypes as W

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

ULONG_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t
HKL = ctypes.c_void_p

# Свои события помечаем dwExtraInfo — так перехватчик отличает их от пальцев.
OURS = 0x51574B31          # «QWK1»: ввод самой программы (исправление) — пропускаем мимо логики
REPLAY = 0x51574B32        # «QWK2»: отложенные нажатия пальцев, отданные заново — как физические

WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x100, 0x101, 0x104, 0x105
WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN = 0x201, 0x204, 0x207
WM_HOTKEY, WM_QUIT, WM_APP = 0x312, 0x12, 0x8000
WM_INPUTLANGCHANGEREQUEST = 0x50
LLKHF_EXTENDED, LLKHF_INJECTED = 0x01, 0x10
INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, KEYEVENTF_SCANCODE = 1, 2, 4, 8
MAPVK_VSC_TO_VK_EX = 3
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 1, 2, 4, 8, 0x4000
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 2

VK_BACK, VK_TAB, VK_RETURN, VK_SHIFT, VK_CONTROL, VK_MENU = 0x08, 0x09, 0x0D, 0x10, 0x11, 0x12
VK_PAUSE, VK_CAPITAL, VK_ESCAPE, VK_SPACE = 0x13, 0x14, 0x1B, 0x20
VK_LSHIFT, VK_RSHIFT, VK_LCONTROL, VK_RCONTROL, VK_LMENU, VK_RMENU = 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5
VK_LWIN, VK_RWIN, VK_APPS = 0x5B, 0x5C, 0x5D
VK_C, VK_V = 0x43, 0x56

SHIFT_VKS = {VK_SHIFT, VK_LSHIFT, VK_RSHIFT}
MOD_VKS = {VK_CONTROL, VK_LCONTROL, VK_RCONTROL, VK_MENU, VK_LMENU, VK_RMENU, VK_LWIN, VK_RWIN}

# Имена клавиш (как в Linux-версии, где это имена keysym) <-> коды VK
VK_NAMES = {
    "Pause": VK_PAUSE, "Scroll_Lock": 0x91, "Caps_Lock": VK_CAPITAL, "Insert": 0x2D, "Menu": VK_APPS,
    "Control_R": VK_RCONTROL, "Alt_R": VK_RMENU, "Print": 0x2C, "Num_Lock": 0x90,
    "Escape": VK_ESCAPE, "Tab": VK_TAB, "Return": VK_RETURN, "BackSpace": VK_BACK, "space": VK_SPACE,
    "Home": 0x24, "End": 0x23, "Prior": 0x21, "Next": 0x22, "Delete": 0x2E,
    "Left": 0x25, "Up": 0x26, "Right": 0x27, "Down": 0x28,
}
VK_NAMES.update({f"F{i}": 0x6F + i for i in range(1, 25)})
NAME_OF_VK = {v: k for k, v in VK_NAMES.items()}


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", W.DWORD), ("scanCode", W.DWORD), ("flags", W.DWORD),
                ("time", W.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", W.POINT), ("mouseData", W.DWORD), ("flags", W.DWORD),
                ("time", W.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", W.WORD), ("wScan", W.WORD), ("dwFlags", W.DWORD),
                ("time", W.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", W.LONG), ("dy", W.LONG), ("mouseData", W.DWORD), ("dwFlags", W.DWORD),
                ("time", W.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", W.DWORD), ("u", _INPUTUNION)]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, W.WPARAM, W.LPARAM)

user32.SetWindowsHookExW.restype = W.HHOOK
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, W.HINSTANCE, W.DWORD]
user32.CallNextHookEx.restype = LRESULT
user32.CallNextHookEx.argtypes = [W.HHOOK, ctypes.c_int, W.WPARAM, W.LPARAM]
user32.UnhookWindowsHookEx.argtypes = [W.HHOOK]
user32.GetMessageW.argtypes = [ctypes.POINTER(W.MSG), W.HWND, W.UINT, W.UINT]
user32.PostThreadMessageW.argtypes = [W.DWORD, W.UINT, W.WPARAM, W.LPARAM]
user32.SendInput.argtypes = [W.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.GetForegroundWindow.restype = W.HWND
user32.GetWindowThreadProcessId.restype = W.DWORD
user32.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
user32.GetKeyboardLayout.restype = HKL
user32.GetKeyboardLayout.argtypes = [W.DWORD]
user32.GetKeyboardLayoutList.argtypes = [ctypes.c_int, ctypes.POINTER(HKL)]
user32.LoadKeyboardLayoutW.restype = HKL
user32.LoadKeyboardLayoutW.argtypes = [W.LPCWSTR, W.UINT]
user32.MapVirtualKeyExW.restype = W.UINT
user32.MapVirtualKeyExW.argtypes = [W.UINT, W.UINT, HKL]
user32.ToUnicodeEx.argtypes = [W.UINT, W.UINT, ctypes.POINTER(ctypes.c_ubyte), W.LPWSTR,
                               ctypes.c_int, W.UINT, HKL]
user32.PostMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.RegisterHotKey.argtypes = [W.HWND, ctypes.c_int, W.UINT, W.UINT]
user32.UnregisterHotKey.argtypes = [W.HWND, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [W.HWND]
user32.GetCursorPos.argtypes = [ctypes.POINTER(W.POINT)]
user32.OpenClipboard.argtypes = [W.HWND]
user32.GetClipboardData.restype = W.HANDLE
user32.GetClipboardData.argtypes = [W.UINT]
user32.SetClipboardData.restype = W.HANDLE
user32.SetClipboardData.argtypes = [W.UINT, W.HANDLE]
user32.IsClipboardFormatAvailable.argtypes = [W.UINT]
user32.RegisterClipboardFormatW.restype = W.UINT
user32.RegisterClipboardFormatW.argtypes = [W.LPCWSTR]
user32.GetClipboardSequenceNumber.restype = W.DWORD
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalLock.argtypes = [W.HGLOBAL]
kernel32.GlobalUnlock.argtypes = [W.HGLOBAL]
kernel32.GlobalAlloc.restype = W.HGLOBAL
kernel32.GlobalAlloc.argtypes = [W.UINT, ctypes.c_size_t]
kernel32.GlobalSize.restype = ctypes.c_size_t
kernel32.GlobalSize.argtypes = [W.HGLOBAL]
kernel32.GetModuleHandleW.restype = W.HMODULE
kernel32.GetModuleHandleW.argtypes = [W.LPCWSTR]
kernel32.GetCurrentThreadId.restype = W.DWORD
kernel32.OpenProcess.restype = W.HANDLE
kernel32.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
kernel32.QueryFullProcessImageNameW.argtypes = [W.HANDLE, W.DWORD, W.LPWSTR, ctypes.POINTER(W.DWORD)]
kernel32.CloseHandle.argtypes = [W.HANDLE]
kernel32.CreateMutexW.restype = W.HANDLE
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, W.BOOL, W.LPCWSTR]


# --- окна и раскладки --------------------------------------------------------
def foreground():
    return user32.GetForegroundWindow()


def window_hkl(hwnd=None):
    """Раскладка (HKL) окна hwnd (по умолчанию — активного)."""
    hwnd = foreground() if hwnd is None else hwnd
    tid = user32.GetWindowThreadProcessId(hwnd, None)
    return user32.GetKeyboardLayout(tid) or 0


def installed_hkls():
    n = user32.GetKeyboardLayoutList(0, None)
    arr = (HKL * max(n, 1))()
    n = user32.GetKeyboardLayoutList(n, arr)
    return [arr[i] for i in range(n)]


def request_hkl(hkl, hwnd=None):
    """Попросить активное окно переключить раскладку (асинхронно)."""
    hwnd = foreground() if hwnd is None else hwnd
    if hwnd:
        user32.PostMessageW(hwnd, WM_INPUTLANGCHANGEREQUEST, 0, hkl)


def window_exe(hwnd=None):
    """Имя программы активного окна, например 'notepad.exe' (в нижнем регистре)."""
    hwnd = foreground() if hwnd is None else hwnd
    pid = W.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(0x1000, False, pid.value)   # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = W.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value.replace("/", "\\").rsplit("\\", 1)[-1].lower()
        return ""
    finally:
        kernel32.CloseHandle(h)


def is_down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def cursor_pos():
    pt = W.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


# --- ввод --------------------------------------------------------------------
def _key_input(vk=0, scan=0, flags=0, extra=OURS):
    i = INPUT(type=INPUT_KEYBOARD)
    i.u.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=extra)
    return i


def send(inputs):
    if not inputs:
        return
    arr = (INPUT * len(inputs))(*inputs)
    user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))


def vk_events(vk, down=True, up=True, extra=OURS):
    out = []
    if down:
        out.append(_key_input(vk=vk, extra=extra))
    if up:
        out.append(_key_input(vk=vk, flags=KEYEVENTF_KEYUP, extra=extra))
    return out


def text_events(text, extra=OURS):
    """Набор текста символами Unicode — не зависит от раскладки окна."""
    out = []
    for ch in text:
        if ch == "\n":
            out += vk_events(VK_RETURN, extra=extra)
            continue
        if ch == "\r":
            continue
        data = ch.encode("utf-16-le")
        for k in range(0, len(data), 2):
            unit = int.from_bytes(data[k:k + 2], "little")
            out.append(_key_input(scan=unit, flags=KEYEVENTF_UNICODE, extra=extra))
            out.append(_key_input(scan=unit, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, extra=extra))
    return out


def replay_events(events):
    """Отдать заново отложенные нажатия пальцев (с теми же кодами клавиш)."""
    out = []
    for e in events:
        flags = KEYEVENTF_SCANCODE if e.scan else 0
        if e.extended:
            flags |= KEYEVENTF_EXTENDEDKEY
        if not e.down:
            flags |= KEYEVENTF_KEYUP
        out.append(_key_input(vk=e.vk if not e.scan else 0, scan=e.scan, flags=flags, extra=REPLAY))
    return out


# --- буфер обмена --------------------------------------------------------------
_EXCLUDE_FORMATS = None


def _exclude_formats():
    global _EXCLUDE_FORMATS
    if _EXCLUDE_FORMATS is None:
        # менеджеры паролей помечают пароли этими форматами
        _EXCLUDE_FORMATS = [user32.RegisterClipboardFormatW(n) for n in (
            "ExcludeClipboardContentFromMonitorProcessing", "Clipboard Viewer Ignore")]
        _EXCLUDE_FORMATS.append(-user32.RegisterClipboardFormatW("CanIncludeInClipboardHistory"))
    return _EXCLUDE_FORMATS


def _open_clipboard(tries=10):
    for _ in range(tries):
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False


def clipboard_seq():
    return user32.GetClipboardSequenceNumber()


def clipboard_text(check_private=False):
    """Текст из буфера; None — нет текста (или, при check_private, это пароль)."""
    if not _open_clipboard():
        return None
    try:
        if check_private:
            for f in _exclude_formats():
                if f > 0 and user32.IsClipboardFormatAvailable(f):
                    return None
                if f < 0 and user32.IsClipboardFormatAvailable(-f):
                    h = user32.GetClipboardData(-f)
                    p = kernel32.GlobalLock(h) if h else None
                    if p:
                        allowed = ctypes.c_uint32.from_address(p).value
                        kernel32.GlobalUnlock(h)
                        if allowed == 0:
                            return None
        if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            return None
        h = user32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return None
        p = kernel32.GlobalLock(h)
        if not p:
            return None
        try:
            return ctypes.wstring_at(p)
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def set_clipboard_text(text):
    data = (text or "").encode("utf-16-le") + b"\0\0"
    if not _open_clipboard():
        return False
    try:
        user32.EmptyClipboard()
        h = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        p = kernel32.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        kernel32.GlobalUnlock(h)
        return bool(user32.SetClipboardData(CF_UNICODETEXT, h))
    finally:
        user32.CloseClipboard()


# --- поток перехвата -------------------------------------------------------------
class KeyEvent:
    __slots__ = ("vk", "scan", "down", "extended", "extra", "hkl", "t")

    def __init__(self, vk, scan, down, extended, extra, hkl):
        self.vk, self.scan, self.down, self.extended, self.extra, self.hkl = vk, scan, down, extended, extra, hkl
        self.t = time.monotonic()


class HookThread:
    """Поток с перехватчиками клавиатуры и мыши и с глобальными сочетаниями.

    on_key(KeyEvent) -> True, чтобы проглотить нажатие; on_click(); on_hotkey(id).
    Колбэки вызываются в этом потоке и должны быть быстрыми (Windows снимает
    перехватчик, если он долго думает)."""

    _REGISTER, _UNREGISTER = WM_APP + 1, WM_APP + 2

    def __init__(self, on_key, on_click, on_hotkey):
        self.on_key, self.on_click, self.on_hotkey = on_key, on_click, on_hotkey
        self.tid = None
        self._ready = threading.Event()
        self._hotkeys = {}
        self._results = {}

    def start(self):
        threading.Thread(target=self._run, name="win-hook", daemon=True).start()
        self._ready.wait(5)

    def stop(self):
        if self.tid:
            user32.PostThreadMessageW(self.tid, WM_QUIT, 0, 0)

    def register_hotkey(self, hid, mods, vk):
        """Зарегистрировать сочетание (из любого потока). True — получилось."""
        self._hotkeys[hid] = (mods, vk)
        ev = threading.Event()
        self._results[hid] = [False, ev]
        user32.PostThreadMessageW(self.tid, self._REGISTER, hid, 0)
        ev.wait(2)
        return self._results[hid][0]

    def unregister_hotkey(self, hid):
        user32.PostThreadMessageW(self.tid, self._UNREGISTER, hid, 0)

    def _run(self):
        self.tid = kernel32.GetCurrentThreadId()

        def kb_proc(code, wparam, lparam):
            if code == 0:
                k = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                down = wparam in (WM_KEYDOWN, WM_SYSKEYDOWN)
                extra = k.dwExtraInfo
                hkl = 0 if extra == OURS else window_hkl()
                ev = KeyEvent(k.vkCode, k.scanCode, down, bool(k.flags & LLKHF_EXTENDED), extra, hkl)
                try:
                    if self.on_key(ev):
                        return 1
                except Exception as e:      # перехватчик не должен падать
                    print("qwertsuken: ошибка в перехватчике:", repr(e), flush=True)
            return user32.CallNextHookEx(None, code, wparam, lparam)

        def mouse_proc(code, wparam, lparam):
            if code == 0 and wparam in (WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN):
                try:
                    self.on_click()
                except Exception as e:
                    print("qwertsuken: ошибка в перехватчике мыши:", repr(e), flush=True)
            return user32.CallNextHookEx(None, code, wparam, lparam)

        self._kb_proc, self._mouse_proc = HOOKPROC(kb_proc), HOOKPROC(mouse_proc)
        hmod = kernel32.GetModuleHandleW(None)
        kb = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kb_proc, hmod, 0)
        ms = user32.SetWindowsHookExW(WH_MOUSE_LL, self._mouse_proc, hmod, 0)
        if not kb:
            print("qwertsuken: не удалось перехватить клавиатуру, ошибка", ctypes.get_last_error(), flush=True)
        self._ready.set()
        msg = W.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                try:
                    self.on_hotkey(msg.wParam)
                except Exception as e:
                    print("qwertsuken: ошибка в сочетании клавиш:", repr(e), flush=True)
            elif msg.message == self._REGISTER:
                hid = msg.wParam
                user32.UnregisterHotKey(None, hid)
                mods, vk = self._hotkeys.get(hid, (0, 0))
                ok = bool(vk) and bool(user32.RegisterHotKey(None, hid, mods | MOD_NOREPEAT, vk))
                res = self._results.get(hid)
                if res:
                    res[0] = ok
                    res[1].set()
            elif msg.message == self._UNREGISTER:
                user32.UnregisterHotKey(None, msg.wParam)
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        user32.UnhookWindowsHookEx(kb)
        user32.UnhookWindowsHookEx(ms)


def single_instance(name="Local\\Qwertsuken"):
    """True, если это первая копия программы."""
    h = kernel32.CreateMutexW(None, False, name)
    single_instance._handle = h          # держим, пока жив процесс
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS
