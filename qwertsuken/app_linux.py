"""qwertsuken для Linux (X11): трей, сокет команд, запуск демона.

    python3 -m qwertsuken            # с иконкой в трее
    python3 -m qwertsuken --no-tray  # без иконки
    python3 -m qwertsuken --debug    # печатать решения в терминал (без записи на диск)
"""
import argparse
import fcntl
import os
import signal
import socket
import sys
import threading

from . import __version__, store
from .daemon import Switcher


def ask_running_instance(command=b"settings", tries=12):
    """Уже запущенный экземпляр: передать ему команду (открыть настройки или историю буфера).
    True — получилось. Он может ещё загружать словари (пара секунд) — поэтому несколько попыток."""
    import time
    for _ in range(tries):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(2)
                s.connect(store.SOCKET_FILE)
                s.sendall(command + b"\n")
            return True
        except OSError:
            time.sleep(0.5)
    return False


def listen_commands(handlers):
    """Сокет для команд от повторного запуска (пункт меню приложений)."""
    try:
        os.unlink(store.SOCKET_FILE)
    except OSError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(store.SOCKET_FILE)
    os.chmod(store.SOCKET_FILE, 0o600)
    srv.listen(2)

    def loop():
        while True:
            conn, _ = srv.accept()
            with conn:
                conn.settimeout(2)
                try:
                    handler = handlers.get(conn.recv(64).strip())
                    if handler:
                        handler()
                except OSError:
                    pass
    threading.Thread(target=loop, name="commands", daemon=True).start()


def run_tray(sw, show_settings_now=False):
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("XApp", "1.0")
    from gi.repository import GLib, Gtk, XApp

    icon = XApp.StatusIcon()
    icon.set_name("qwertsuken")

    from .x11 import GroupWatcher
    try:
        watcher = GroupWatcher(lambda group: refresh())
    except Exception as e:      # значок без раскладки лучше, чем никакого
        watcher = None
        print("qwertsuken: не слежу за раскладкой:", repr(e), flush=True)

    def refresh():
        g = watcher.group if watcher else -1
        layout = sw.km.layouts[g] if 0 <= g < len(sw.km.layouts) else None
        icon.set_icon_name(store.layout_icon(layout, sw.enabled))
        icon.set_tooltip_text("Раскладка: " + store.LAYOUT_NAMES.get(layout, layout or "неизвестна")
                              + "\nQwertsuken: " + ("включён" if sw.enabled else "выключен")
                              + "\nPause или двойной Shift — исправить/отменить слово")
        item_toggle.handler_block(h)
        item_toggle.set_active(sw.enabled)
        item_toggle.handler_unblock(h)
        return False

    def open_settings(*_):
        from .settings import show_settings
        show_settings(sw)

    menu = Gtk.Menu()
    item_toggle = Gtk.CheckMenuItem(label="Автопереключение")
    h = item_toggle.connect("toggled", lambda it: sw.set_enabled(it.get_active()))
    menu.append(item_toggle)
    try:
        from .clipboard import ClipboardManager
        sw.clip = ClipboardManager(sw)
    except Exception as e:  # история буфера не должна ломать переключатель
        print("qwertsuken: история буфера недоступна:", e)
    if sw.clip:
        accel = sw.cfg.get("clip_hotkey") or "<Super>v"
        key, mods = Gtk.accelerator_parse(accel)
        item_clip = Gtk.MenuItem(label="История буфера — " + Gtk.accelerator_get_label(key, mods))
        item_clip.connect("activate", lambda *_: GLib.timeout_add(200, lambda: sw.clip.show_popup() and False))
        menu.append(item_clip)
    item_settings = Gtk.MenuItem(label="Настройки…")
    item_settings.connect("activate", open_settings)
    menu.append(item_settings)
    menu.append(Gtk.SeparatorMenuItem())
    item_quit = Gtk.MenuItem(label="Выход")
    item_quit.connect("activate", lambda *_: Gtk.main_quit())
    menu.append(item_quit)
    menu.show_all()
    icon.set_secondary_menu(menu)
    icon.set_primary_menu(menu)
    icon.connect("activate", lambda *_: None)

    sw.listeners.append(lambda: GLib.idle_add(refresh))
    refresh()
    try:
        listen_commands({
            b"settings": lambda: GLib.idle_add(lambda: (open_settings(), False)[1]),
            b"clipboard": lambda: GLib.idle_add(lambda: (sw.clip and sw.clip.show_popup(), False)[1]),
        })
    except OSError as e:
        print("qwertsuken: сокет команд недоступен:", e)
    if show_settings_now:
        GLib.idle_add(lambda: (open_settings(), False)[1])
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, Gtk.main_quit)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, Gtk.main_quit)
    Gtk.main()
    if sw.clip:
        sw.clip.save_now()      # выход из трея или выключение — не потерять последние секунды


def settings_shot(out_dir):
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk
    from .settings import SettingsPanel
    sw = Switcher()
    os.makedirs(out_dir, exist_ok=True)
    win = Gtk.OffscreenWindow()
    panel = SettingsPanel(sw)
    panel.set_size_request(620, 480)
    win.add(panel)
    win.show_all()
    for i in range(panel.nb.get_n_pages()):
        panel.nb.set_current_page(i)
        for _ in range(50):
            Gtk.main_iteration_do(False)
        pb = win.get_pixbuf()
        pb.savev(os.path.join(out_dir, f"tab{i}.png"), "png", [], [])
    print("ok", panel.nb.get_n_pages())


def main():
    ap = argparse.ArgumentParser(prog="qwertsuken")
    ap.add_argument("--no-tray", action="store_true", help="без иконки в трее")
    ap.add_argument("--debug", action="store_true", help="печатать решения в терминал")
    ap.add_argument("--settings", action="store_true", help="открыть окно настроек")
    ap.add_argument("--clipboard", action="store_true", help="открыть историю буфера обмена")
    ap.add_argument("--version", action="version", version=f"qwertsuken {__version__}")
    ap.add_argument("--settings-shot", metavar="DIR", help=argparse.SUPPRESS)
    args = ap.parse_args()

    if args.settings_shot:              # служебное: отрисовать вкладки настроек в PNG
        settings_shot(args.settings_shot)
        return

    if args.clipboard:                  # из сочетания клавиш рабочего стола
        sys.exit(0 if ask_running_instance(b"clipboard", tries=2) else 1)

    store.migrate_from_perekluk()
    lock = open(os.path.join(os.path.dirname(store.LOG_FILE), "qwertsuken.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        # уже запущен: повторный запуск (например из меню) открывает настройки
        if ask_running_instance():
            return
        print("qwertsuken уже запущен", file=sys.stderr)
        sys.exit(1)

    first_run = not os.path.exists(store.CONFIG_FILE)
    if first_run or store.autostart_enabled():
        store.set_autostart(True)   # первый запуск — включить; иначе обновить путь к программе

    if not sys.stdout.isatty() and not args.debug:  # из автозапуска — журнал в файл
        # (с --debug слова печатаются только в терминал/канал вызвавшего, не в журнал)
        os.makedirs(os.path.dirname(store.LOG_FILE), exist_ok=True)
        log = open(store.LOG_FILE, "a", buffering=1, encoding="utf-8")
        sys.stdout = sys.stderr = log

    sw = Switcher(debug=args.debug)
    print(f"qwertsuken: раскладки {','.join(sw.km.layouts)}, словари {', '.join(sorted(sw.dicts))}; "
          f"{'включён' if sw.enabled else 'выключен'}", flush=True)
    worker = sw.start()
    if os.environ.get("XDG_CURRENT_DESKTOP", "").lower().find("cinnamon") >= 0:
        from .x11 import IBusGuard
        IBusGuard.watch(lambda: sw.cfg.get("stop_ibus", True), lambda m: print("qwertsuken:", m, flush=True))

    if not args.no_tray:
        try:
            run_tray(sw, show_settings_now=args.settings or first_run)
            sw.stop()
            return
        except (ImportError, ValueError) as e:
            print("qwertsuken: трей недоступен, работаю без иконки:", e, file=sys.stderr)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    while worker.is_alive() and not stop.wait(0.5):
        pass
    sw.stop()


if __name__ == "__main__":
    main()
