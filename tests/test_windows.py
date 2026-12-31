"""Проверки Windows-части (запускаются только на Windows, в GitHub Actions).

1) раскладки: символы клавиш в us/ru/ua через ToUnicodeEx;
2) живой тест: окно Tk, движок, «пальцы» через SendInput — ghbdtn → привет.
"""
import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

if sys.platform != "win32":
    print("пропуск: не Windows")
    sys.exit(0)

from qwertsuken.win import api  # noqa: E402
from qwertsuken.win.keymap import WinKeymap  # noqa: E402

HKLS = [api.user32.LoadKeyboardLayoutW(k, 0) for k in ("00000409", "00000419", "00000422")]


def test_keymap_chars():
    km = WinKeymap(HKLS)
    assert km.layouts == ["us", "ru", "ua"], km.layouts
    assert km.render(km.keys_for("ghbdtn", 0), 1) == "привет"
    assert km.render(km.keys_for("Ghbdtn?", 0), 1) == "Привет,"
    assert km.render(km.keys_for("ghbdsn", 0), 2) == "привіт"
    assert km.char(0x10, 0) == "q" and km.char(0x10, 1) == "й" and km.char(0x10, 0, True) == "Q"
    assert km.is_text_key(0x1A) and not km.is_text_key(0x39)   # [ / х — да, пробел — нет


def test_layout_icons():
    """Значок в трее: картинка есть для каждой раскладки, и окно приложения её определяет."""
    from qwertsuken import store
    for lay in ("us", "ru", "ua", "xx"):
        for on in (True, False):
            assert os.path.exists(store.layout_icon(lay, on, "png")), lay
    from qwertsuken.win.app import App
    from qwertsuken.win.engine import WinSwitcher
    sw = WinSwitcher()
    sw.km = WinKeymap(HKLS)
    app, seen = App(sw), []
    app._start_tray()
    assert app.tray, "значок не создан"
    app._refresh_tray = lambda: seen.append(app.layout)
    app.root.deiconify()
    app.root.update()
    app.root.focus_force()
    for hkl, want in ((HKLS[1], "ru"), (HKLS[2], "ua"), (HKLS[0], "us")):
        api.user32.ActivateKeyboardLayout(api.HKL(hkl), 0)
        app.root.update()
        app._watch_layout()
        assert app.layout == want, (app.layout, want)
    print("значок:", seen)
    app.tray.stop()
    app.root.destroy()


def test_parse_accel():
    from qwertsuken.win.engine import accel_label, parse_accel
    assert parse_accel("<Super><Shift>v") == (api.MOD_WIN | api.MOD_SHIFT, ord("V"))
    assert parse_accel("<Control><Alt>F5") == (api.MOD_CONTROL | api.MOD_ALT, 0x74)
    assert accel_label("<Control><Shift>v") == "Ctrl+Shift+V"


def _physical(text, km, group=0, delay=0.04):
    """Напечатать text «пальцами»: скан-коды через SendInput без метки программы.
    «|» — нажать Pause (клавиша исправления)."""
    for ch in text:
        if ch == "|":
            api.send(api.vk_events(api.VK_PAUSE, extra=0))
            time.sleep(0.3)
            continue
        if ch == " ":
            scan, sh = 0x39, False
        else:
            scan, sh = km.key_for(ch, group)
        ev = []
        if sh:
            ev.append(api._key_input(scan=0x2A, flags=api.KEYEVENTF_SCANCODE, extra=0))
        ev.append(api._key_input(scan=scan, flags=api.KEYEVENTF_SCANCODE, extra=0))
        ev.append(api._key_input(scan=scan, flags=api.KEYEVENTF_SCANCODE | api.KEYEVENTF_KEYUP, extra=0))
        if sh:
            ev.append(api._key_input(scan=0x2A, flags=api.KEYEVENTF_SCANCODE | api.KEYEVENTF_KEYUP, extra=0))
        api.send(ev)
        time.sleep(delay)


def _live(script, timeout=40):
    """Окно с полем ввода и движок; script(sw) печатает «пальцами». Возвращает текст окна."""
    import tkinter as tk
    os.environ.setdefault("APPDATA", os.path.join(os.getcwd(), "tmp-appdata"))
    from qwertsuken.win.engine import WinSwitcher
    for h in HKLS:                       # раскладки должны быть в списке Windows
        api.user32.LoadKeyboardLayoutW(f"{h & 0xFFFF:08X}", 1)
    sw = WinSwitcher(debug=True)
    sw.km = WinKeymap(HKLS)
    sw.det.km = sw.km
    sw.start()
    root = tk.Tk()
    root.title("qwertsuken-test")
    ent = tk.Text(root, width=60, height=4)
    ent.pack()
    root.update()
    root.focus_force()
    ent.focus_force()
    root.update()
    api.request_hkl(HKLS[0], int(root.frame(), 16))
    result = {}

    def typist():
        time.sleep(1.0)
        script(sw)
        time.sleep(1.5)
        result["done"] = True

    threading.Thread(target=typist, daemon=True).start()
    t0 = time.time()
    while "done" not in result and time.time() - t0 < timeout:
        root.update()
        time.sleep(0.01)
    text = ent.get("1.0", "end").strip()
    root.destroy()
    sw.stop()
    print("в окне:", repr(text))
    return text


def test_live_correction():
    """Движок исправляет «ghbdtn rfr ltkf» на «привет как дела»."""
    def script(sw):
        _physical("ghbdtn rfr ltkf ", sw.km, 0, delay=0.06)
        time.sleep(1.0)
        _physical("ghbdtn hello rfr world ", sw.km, 0, delay=0.03)
    text = _live(script)
    assert text.startswith("привет как дела"), text


def test_live_undo_repeats():
    """Pause после исправления отменяет, ещё раз — возвращает, и так сколько угодно."""
    def script(sw):
        _physical("ghbdtn |", sw.km, 0, delay=0.06)       # привет → ghbdtn
        _physical("|", sw.km, 0)                          # → привет
        _physical("|", sw.km, 0)                          # → ghbdtn
    text = _live(script)
    assert text == "ghbdtn", text


def test_live_manual_before_space_kept():
    """Слово, переведённое клавишей до пробела, автомат на пробеле не возвращает."""
    def script(sw):
        _physical("test|", sw.km, 0, delay=0.06)          # test → еуые
        _physical(" ", sw.km, 0)
    text = _live(script)
    assert text == "еуые", text


def test_live_typo():
    def script(sw):
        sw.cfg["spellcheck"] = True
        _physical("ghdbtn ", sw.km, 0, delay=0.06)        # «првиет» в английской раскладке
    text = _live(script)
    assert text == "привет", text


if __name__ == "__main__":
    fails = 0
    only = sys.argv[1:]
    for name, fn in list(globals().items()):
        if name.startswith("test_") and (not only or name in only):
            try:
                fn()
                print("ok  ", name)
            except AssertionError as e:
                fails += 1
                print("FAIL", name, e)
    sys.exit(1 if fails else 0)
