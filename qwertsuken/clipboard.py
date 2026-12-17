"""История буфера обмена (GTK): слежение за буфером и выделением, окно по Super+V.

- Скопированное (CLIPBOARD) и выделенное (PRIMARY) попадает в историю.
  Сам буфер обмена не трогаем: Ctrl+V работает как обычно.
- Пароли из менеджеров паролей (метка x-kde-passwordManagerHint) и всё из программ-исключений
  в историю не попадают. История сохраняется в ~/.local/share/qwertsuken/clipboard.json (права 600),
  если не выключено «Сохранять после перезагрузки».
- Выбор в окне истории кладёт текст в буфер и вставляет его в окно, где был курсор.
"""
import os

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from . import store  # noqa: E402
from .cliphistory import COPY, SELECTION, History  # noqa: E402
from .x11 import WindowTools  # noqa: E402

PASSWORD_HINTS = {"x-kde-passwordManagerHint"}
SELECTION_DEBOUNCE_MS = 600
TERMINALS = {"gnome-terminal", "gnome-terminal-server", "mate-terminal", "xfce4-terminal", "tilix",
             "terminator", "konsole", "xterm", "uxterm", "alacritty", "kitty", "wezterm",
             "org.wezfurlong.wezterm", "urxvt", "st-256color", "guake", "tilda", "x-terminal-emulator"}


class CinnamonHotkey:
    """Сочетание клавиш через настройки Cinnamon. Cinnamon сам держит клавишу Super,
    поэтому Super+V обычным захватом клавиш (Keybinder) не поймать — сочетание
    регистрируется как пользовательское и запускает «qwertsuken --clipboard»."""
    ID = "qwertsuken-clipboard"
    LIST_SCHEMA = "org.cinnamon.desktop.keybindings"
    ITEM_SCHEMA = "org.cinnamon.desktop.keybindings.custom-keybinding"
    PATH = "/org/cinnamon/desktop/keybindings/custom-keybindings/qwertsuken-clipboard/"

    @classmethod
    def available(cls):
        src = Gio.SettingsSchemaSource.get_default()
        return bool(src and src.lookup(cls.LIST_SCHEMA, True) and src.lookup(cls.ITEM_SCHEMA, True)
                    and "cinnamon" in (GLib.getenv("XDG_CURRENT_DESKTOP") or "").lower())

    def __init__(self):
        self.lst = Gio.Settings.new(self.LIST_SCHEMA)
        self.item = Gio.Settings.new_with_path(self.ITEM_SCHEMA, self.PATH)

    def set(self, accel):
        self.item.set_string("name", "Qwertsuken — история буфера")
        self.item.set_string("command", store.command_line("--clipboard"))
        self.item.set_strv("binding", [accel])
        ids = list(self.lst.get_strv("custom-list"))
        if self.ID not in ids:
            self.lst.set_strv("custom-list", ids + [self.ID])
        Gio.Settings.sync()
        return True

    def clear(self):
        ids = list(self.lst.get_strv("custom-list"))
        if self.ID in ids:
            ids.remove(self.ID)
            self.lst.set_strv("custom-list", ids)
        self.item.set_strv("binding", [])
        Gio.Settings.sync()


class ClipboardManager:
    def __init__(self, sw):
        self.sw = sw
        self.history = History(int(sw.cfg.get("clip_size", 50)))
        self.clip = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        self.primary = Gtk.Clipboard.get(Gdk.SELECTION_PRIMARY)
        self.windows = WindowTools()
        self.listeners = []          # окно истории/настроек обновляются по изменению
        self._sel_timer = None
        self._bound = None
        self.popup = None
        self._save_timer = None
        if self.persist:
            self.history.load(store.CLIP_FILE)
        self.clip.connect("owner-change", self._on_clipboard)
        self.primary.connect("owner-change", self._on_primary)
        self._kb = self._desk = None
        if CinnamonHotkey.available():
            self._desk = CinnamonHotkey()
        else:
            try:
                gi.require_version("Keybinder", "3.0")
                from gi.repository import Keybinder
                Keybinder.init()
                self._kb = Keybinder
            except (ValueError, ImportError):
                print("qwertsuken: нет gir1.2-keybinder-3.0 — окно истории только из меню трея")
        self.rebind()
        sw.option_listeners.append(self._on_option)

    # --- настройки ---------------------------------------------------------
    @property
    def enabled(self):
        return bool(self.sw.cfg.get("clip_history", True))

    @property
    def persist(self):
        return self.enabled and bool(self.sw.cfg.get("clip_persist", True))

    def _on_option(self, key, value):
        if key in ("clip_hotkey", "clip_history"):
            self.rebind()
        elif key == "clip_size":
            self.history.resize(value)
            self._changed()
        if key == "clip_history" and not value:
            self.history.clear()
            self._changed()
        if key in ("clip_persist", "clip_history"):
            if self.persist:
                self.save_now()
            else:
                self._forget_file()

    # --- сохранение на диск --------------------------------------------------
    def _schedule_save(self):
        if not self.persist:
            return
        if self._save_timer:
            GLib.source_remove(self._save_timer)
        self._save_timer = GLib.timeout_add_seconds(2, self._save_tick)

    def _save_tick(self):
        self._save_timer = None
        self.save_now()
        return False

    def save_now(self):
        if not self.persist:
            return
        try:
            self.history.save(store.CLIP_FILE)
        except OSError as e:
            print("qwertsuken: не удалось сохранить историю буфера:", e, flush=True)

    def _forget_file(self):
        if self._save_timer:
            GLib.source_remove(self._save_timer)
            self._save_timer = None
        try:
            os.remove(store.CLIP_FILE)
        except OSError:
            pass

    def rebind(self, suspend=False):
        """Привязать (или снять) глобальную клавишу. suspend=True — снять на время захвата."""
        accel = self.sw.cfg.get("clip_hotkey") or "<Super>v"
        if self._desk:
            if self.enabled and not suspend:
                self._desk.set(accel)
            else:
                self._desk.clear()
            return
        if not self._kb:
            return
        if self._bound:
            self._kb.unbind(self._bound)
            self._bound = None
        accel = self.sw.cfg.get("clip_hotkey") or "<Super>v"
        if self.enabled and not suspend:
            if self._kb.bind(accel, lambda *_: self.show_popup()):
                self._bound = accel
            else:
                print(f"qwertsuken: клавиша {accel} занята другой программой")

    def _changed(self):
        self._schedule_save()
        for cb in self.listeners:
            cb()

    # --- слежение ----------------------------------------------------------
    def _skip_source(self):
        ex = self.sw.cfg.get("excluded_apps") or []
        return bool(ex) and self.windows.active_class() in ex

    def _on_clipboard(self, clip, _ev):
        if not self.enabled:
            return
        clip.request_targets(self._got_targets, None)

    def _got_targets(self, clip, atoms, *_):
        names = {a.name() for a in (atoms or [])}
        self._log("буфер изменён, форматов:", len(names))
        if names & PASSWORD_HINTS or self._skip_source():
            return
        clip.request_text(lambda _c, text, _d: self._add(text, COPY), None)

    def _on_primary(self, _clip, _ev):
        if not self.enabled or not self.sw.cfg.get("clip_selections", True):
            return
        if self._sel_timer:
            GLib.source_remove(self._sel_timer)
        # выделение меняется, пока его тянут мышью, — берём, когда успокоится
        self._sel_timer = GLib.timeout_add(SELECTION_DEBOUNCE_MS, self._read_primary)

    def _read_primary(self):
        self._sel_timer = None
        if not self._skip_source():
            self.primary.request_text(lambda _c, text, _d: self._add(text, SELECTION), None)
        return False

    def _add(self, text, kind):
        self._log("в историю:", kind, len(text or ""), "симв.")
        if text and self.history.add(text, kind):
            self._changed()

    # --- вставка -----------------------------------------------------------
    def paste(self, text):
        """Положить text в буфер и вставить в окно, которое было активно."""
        self.history.add(text, COPY)
        self.clip.set_text(text, -1)
        self.clip.store()
        self._changed()
        # даём фокусу вернуться в прежнее окно и жмём Ctrl+V (в терминалах Ctrl+Shift+V)
        GLib.timeout_add(150, self._send_paste)

    def _log(self, *a):
        if self.sw.debug:
            print("clip:", *a, flush=True)

    def _send_paste(self):
        cls = (self.windows.active_class() or "").lower()
        self._log("вставка в", cls or "?")
        self.sw.paste_keys(terminal=cls in TERMINALS)
        return False

    def show_popup(self):
        if not self.enabled:
            return
        if self.popup is None:
            self.popup = HistoryPopup(self)
        self.popup.open()


class HistoryPopup(Gtk.Window):
    """Небольшое окно со списком у курсора мыши."""

    def __init__(self, mgr):
        # всплывающее окно (как меню): оконный менеджер не забирает фокус у программы,
        # где печатали, а клавиатуру мы захватываем сами на время показа
        super().__init__(type=Gtk.WindowType.POPUP, title="Qwertsuken — история буфера")
        self.mgr = mgr
        self.set_type_hint(Gdk.WindowTypeHint.POPUP_MENU)
        self.set_default_size(480, 400)
        self.set_size_request(480, 400)
        self._grabbed = False
        self.get_style_context().add_class("qk-popup")

        frame = Gtk.Frame()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_border_width(8)
        frame.add(box)
        self.add(frame)

        head = Gtk.Box(spacing=8)
        title = Gtk.Label(xalign=0)
        title.set_markup("<b>История буфера</b>")
        head.pack_start(title, True, True, 0)
        hint = Gtk.Label(label="Enter — вставить · 1–9 · Del — убрать · Esc")
        hint.get_style_context().add_class("dim-label")
        head.pack_end(hint, False, False, 0)
        box.pack_start(head, False, False, 0)

        self.search = Gtk.SearchEntry(placeholder_text="Поиск")
        self.search.connect("search-changed", lambda *_: self.refill())
        self.search.connect("activate", lambda *_: self.choose_selected())
        box.pack_start(self.search, False, False, 0)

        self.list = Gtk.ListBox()
        self.list.set_activate_on_single_click(True)
        self.list.connect("row-activated", lambda _l, row: self.choose(row.index))
        self.empty = Gtk.Label(label="Пока пусто: скопируй или выделите текст")
        self.empty.get_style_context().add_class("dim-label")
        self.list.set_placeholder(self.empty)
        self.empty.show()
        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.add(self.list)
        box.pack_start(sc, True, True, 0)

        self.connect("key-press-event", self._on_key)
        self.connect("button-press-event", self._on_button)
        self.connect("grab-broken-event", lambda *_: self.close_popup())
        mgr.listeners.append(lambda: self.get_visible() and self.refill())

    def refill(self):
        for ch in self.list.get_children():
            self.list.remove(ch)
        shown = self.mgr.history.search(self.search.get_text())
        for n, (index, item) in enumerate(shown):
            row = Gtk.ListBoxRow()
            row.index = index
            line = Gtk.Box(spacing=10)
            line.set_border_width(6)
            num = Gtk.Label(label=str(n + 1) if n < 9 else " ")
            num.set_width_chars(1)
            num.get_style_context().add_class("dim-label")
            text = Gtk.Label(label=item.preview(120), xalign=0)
            text.set_ellipsize(Pango.EllipsizeMode.END)
            text.set_tooltip_text(item.text[:2000])
            line.pack_start(num, False, False, 0)
            line.pack_start(text, True, True, 0)
            if item.kind == SELECTION:
                tag = Gtk.Label(label="выделено")
                tag.get_style_context().add_class("dim-label")
                line.pack_end(tag, False, False, 0)
            row.add(line)
            self.list.add(row)
        self.list.show_all()
        first = self.list.get_row_at_index(0)
        if first:
            self.list.select_row(first)

    def open(self):
        self.search.set_text("")
        self.refill()
        self._place_at_pointer()
        self.show_all()
        self.search.grab_focus()
        GLib.timeout_add(30, self._grab)    # окно должно успеть появиться на экране

    def _grab(self, tries=[0]):
        seat = Gdk.Display.get_default().get_default_seat()
        st = seat.grab(self.get_window(), Gdk.SeatCapabilities.ALL, True, None, None, None, None)
        self.mgr._log("захват клавиатуры:", st.value_nick)
        if st == Gdk.GrabStatus.SUCCESS:
            self._grabbed = True
            self.grab_add()
            tries[0] = 0
            return False
        tries[0] += 1
        if tries[0] < 20:                    # клавиатура ещё зажата (Super) — повторим
            return True
        tries[0] = 0
        self.close_popup()
        return False

    def close_popup(self):
        if self._grabbed:
            Gdk.Display.get_default().get_default_seat().ungrab()
            self.grab_remove()
            self._grabbed = False
        self.hide()

    def _on_button(self, _w, ev):
        w, h = self.get_size()
        wx, wy = self.get_position()
        if not (wx <= ev.x_root < wx + w and wy <= ev.y_root < wy + h):
            self.close_popup()              # клик мимо окна — закрыть
            return True
        return False

    def _place_at_pointer(self):
        display = Gdk.Display.get_default()
        _screen, x, y = display.get_default_seat().get_pointer().get_position()
        geo = display.get_monitor_at_point(x, y).get_workarea()
        w, h = self.get_default_size()
        x = min(max(geo.x, x - 20), geo.x + geo.width - w)
        y = min(max(geo.y, y - 20), geo.y + geo.height - h)
        self.move(x, y)

    def selected_index(self):
        row = self.list.get_selected_row()
        return row.index if row else None

    def choose(self, index):
        items = self.mgr.history.items
        if index is None or not 0 <= index < len(items):
            return
        text = items[index].text
        self.mgr._log("выбрана запись", index + 1, "из", len(items))
        self.close_popup()
        self.mgr.paste(text)

    def choose_selected(self):
        self.choose(self.selected_index())

    def _move(self, delta):
        rows = self.list.get_children()
        if not rows:
            return
        cur = self.list.get_selected_row()
        i = rows.index(cur) if cur in rows else -1
        row = rows[max(0, min(len(rows) - 1, i + delta))]
        self.list.select_row(row)
        row.grab_focus()
        self.search.grab_focus_without_selecting()

    def _on_key(self, _w, ev):
        key = Gdk.keyval_name(ev.keyval) or ""
        self.mgr._log("клавиша", key)
        if key == "Escape":
            self.close_popup()
            return True
        if key in ("Return", "KP_Enter"):
            self.choose_selected()
            return True
        if key == "Down":
            self._move(1)
            return True
        if key == "Up":
            self._move(-1)
            return True
        if key == "Delete" and not self.search.get_text():
            i = self.selected_index()
            if i is not None:
                self.mgr.history.remove(i)
                self.mgr._changed()
                self.refill()
            return True
        if not self.search.get_text() and len(key) == 1 and key in "123456789":
            row = self.list.get_row_at_index(int(key) - 1)
            self.mgr._log("строк в списке:", len(self.list.get_children()), "в истории:",
                          len(self.mgr.history.items))
            if row:
                self.choose(row.index)
            return True
        return False
