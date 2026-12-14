"""perekluk — автоматический переключатель раскладки для Linux (X11).

    python3 -m perekluk            # с иконкой в трее
    python3 -m perekluk --no-tray  # без иконки
    python3 -m perekluk --debug    # печатать решения в терминал (без записи на диск)
"""
import argparse
import signal
import sys
import threading

from .daemon import Switcher


def run_tray(sw):
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("XApp", "1.0")
    from gi.repository import GLib, Gtk, XApp

    icon = XApp.StatusIcon()
    icon.set_name("perekluk")

    def refresh():
        icon.set_icon_name("input-keyboard" if sw.enabled else "input-keyboard-symbolic")
        icon.set_tooltip_text("Perekluk: " + ("включён" if sw.enabled else "выключен")
                              + "\nPause или двойной Shift — исправить/отменить слово")
        icon.set_label("" if sw.enabled else "выкл")
        item_toggle.handler_block(h)
        item_toggle.set_active(sw.enabled)
        item_toggle.handler_unblock(h)
        return False

    menu = Gtk.Menu()
    item_toggle = Gtk.CheckMenuItem(label="Автопереключение")
    h = item_toggle.connect("toggled", lambda it: sw.set_enabled(it.get_active()))
    menu.append(item_toggle)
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


def main():
    ap = argparse.ArgumentParser(prog="perekluk")
    ap.add_argument("--no-tray", action="store_true", help="без иконки в трее")
    ap.add_argument("--debug", action="store_true", help="печатать решения в терминал")
    args = ap.parse_args()

    sw = Switcher(debug=args.debug)
    print(f"perekluk: раскладки {','.join(sw.km.layouts)}, словари {', '.join(sorted(sw.dicts))}; "
          f"{'включён' if sw.enabled else 'выключен'}", flush=True)
    worker = sw.start()

    if not args.no_tray:
        try:
            run_tray(sw)
            sw.stop()
            return
        except (ImportError, ValueError) as e:
            print("perekluk: трей недоступен, работаю без иконки:", e, file=sys.stderr)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    while worker.is_alive() and not stop.wait(0.5):
        pass
    sw.stop()


if __name__ == "__main__":
    main()
