"""Тестовое окно: поле ввода, текст каждые 50 мс пишется в файл (аргумент)."""
import os
import sys
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk

w = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
w.set_default_size(880, 120)
v = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD)
w.add(v)
w.show_all()


def dump():
    b = v.get_buffer()
    with open(sys.argv[1] + ".tmp", "w") as f:
        f.write(b.get_text(b.get_start_iter(), b.get_end_iter(), True))
    os.replace(sys.argv[1] + ".tmp", sys.argv[1])
    return True


GLib.timeout_add(50, dump)
Gtk.main()
