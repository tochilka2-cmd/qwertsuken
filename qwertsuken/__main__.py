"""qwertsuken — автоматический переключатель раскладки для Linux (X11).

    python3 -m qwertsuken            # с иконкой в трее
    python3 -m qwertsuken --no-tray  # без иконки
    python3 -m qwertsuken --debug    # печатать решения в терминал (без записи на диск)
"""
import argparse
import fcntl
import os
import signal
import sys
import threading

from . import store
from .daemon import Switcher


def run_tray(sw):
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("XApp", "1.0")
    from gi.repository import GLib, Gtk, XApp

    icon = XApp.StatusIcon()
    icon.set_name("qwertsuken")

    def refresh():
        icon.set_icon_name(store.ICON if sw.enabled else store.ICON_OFF)
        icon.set_tooltip_text("Qwertsuken: " + ("включён" if sw.enabled else "выключен")
                              + "\nPause или двойной Shift — исправить/отменить слово")
        icon.set_label("" if sw.enabled else "выкл")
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
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, Gtk.main_quit)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, Gtk.main_quit)
    Gtk.main()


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
    ap.add_argument("--settings-shot", metavar="DIR", help=argparse.SUPPRESS)
    args = ap.parse_args()

    if args.settings_shot:              # служебное: отрисовать вкладки настроек в PNG
        settings_shot(args.settings_shot)
        return

    store.migrate_from_perekluk()
    lock = open(os.path.join(os.path.dirname(store.LOG_FILE), "qwertsuken.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("qwertsuken уже запущен", file=sys.stderr)
        sys.exit(1)

    if not sys.stdout.isatty() and not args.debug:  # из автозапуска — журнал в файл
        # (с --debug слова печатаются только в терминал/канал вызвавшего, не в журнал)
        os.makedirs(os.path.dirname(store.LOG_FILE), exist_ok=True)
        log = open(store.LOG_FILE, "a", buffering=1, encoding="utf-8")
        sys.stdout = sys.stderr = log

    sw = Switcher(debug=args.debug)
    print(f"qwertsuken: раскладки {','.join(sw.km.layouts)}, словари {', '.join(sorted(sw.dicts))}; "
          f"{'включён' if sw.enabled else 'выключен'}", flush=True)
    worker = sw.start()

    if not args.no_tray:
        try:
            run_tray(sw)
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
