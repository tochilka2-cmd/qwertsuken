"""Окно настроек qwertsuken (GTK 3). Открывается из меню иконки в трее."""
import os
import subprocess
import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango  # noqa: E402

from . import store  # noqa: E402

LANG_NAMES = {"en": "Английский", "ru": "Русский", "uk": "Украинский"}
DICT_PACKAGES = {"en": "hunspell-en-us", "ru": "hunspell-ru", "uk": "hunspell-uk"}

CSS = b"""
.pk-title { font-size: 15px; font-weight: bold; }
.pk-hint { opacity: 0.7; font-size: 12px; }
.pk-key { font-family: monospace; font-size: 15px; font-weight: bold;
          padding: 4px 12px; border-radius: 6px;
          background: alpha(@theme_fg_color, 0.08); }
"""


def _label(text, cls=None, wrap=True, xalign=0.0):
    lb = Gtk.Label(label=text, xalign=xalign)
    lb.set_line_wrap(wrap)
    if wrap:
        lb.set_max_width_chars(60)
    if cls:
        lb.get_style_context().add_class(cls)
    return lb


def _page():
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
    box.set_border_width(18)
    return box


def _row(title, hint, widget):
    """Строка: заголовок + пояснение слева, переключатель справа."""
    row = Gtk.Box(spacing=16)
    text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
    text.pack_start(_label(title), False, False, 0)
    if hint:
        text.pack_start(_label(hint, "pk-hint"), False, False, 0)
    row.pack_start(text, True, True, 0)
    widget.set_valign(Gtk.Align.CENTER)
    row.pack_end(widget, False, False, 0)
    return row


class SettingsPanel(Gtk.Box):
    """Всё содержимое окна; sw — работающий Switcher (настройки применяются сразу)."""

    def __init__(self, sw):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.sw = sw
        prov = Gtk.CssProvider()
        prov.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), prov,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.nb = Gtk.Notebook()
        self.pack_start(self.nb, True, True, 0)
        for title, build in (("Основное", self._main), ("Клавиши", self._keys),
                             ("Программы", self._apps), ("Слова", self._words),
                             ("Буфер обмена", self._clipboard), ("Журнал", self._about)):
            self.nb.append_page(build(), Gtk.Label(label=title))

    # --- Основное ----------------------------------------------------------
    def _switch(self, active, on_change):
        s = Gtk.Switch(active=bool(active))
        s.connect("notify::active", lambda w, _p: on_change(w.get_active()))
        return s

    def _main(self):
        p = _page()
        cfg = self.sw.cfg
        p.pack_start(_row("Автопереключение раскладки",
                          "Исправлять слова, набранные не в той раскладке",
                          self._switch(cfg.get("enabled"), lambda v: self.sw.set_option("enabled", v))),
                     False, False, 0)
        p.pack_start(_row("Запускать при входе в систему", None,
                          self._switch(store.autostart_enabled(), store.set_autostart)), False, False, 0)
        p.pack_start(_row("Щелчок при исправлении", "Короткий звук, когда слово исправлено",
                          self._switch(cfg.get("sound"), lambda v: self.sw.set_option("sound", v))),
                     False, False, 0)
        p.pack_start(_row("Исправлять опечатки",
                          "Переставленные, пропущенные, лишние буквы и соседняя клавиша: "
                          "«првиет» → «привет». Только слова от 5 строчных букв и только если "
                          "вариант один. Отмена — той же клавишей, слово запомнится.",
                          self._switch(cfg.get("spellcheck", True),
                                       lambda v: self.sw.set_option("spellcheck", v))), False, False, 0)
        p.pack_start(_row("Останавливать IBus",
                          "Cinnamon запускает IBus при входе, а он переставляет буквы при исправлении. "
                          "Не трогаем, если в IBus есть китайский, японский и т. п. ввод. "
                          "Изменение действует со следующего входа в систему.",
                          self._switch(cfg.get("stop_ibus", True),
                                       lambda v: self.sw.set_option("stop_ibus", v))), False, False, 0)

        p.pack_start(Gtk.Separator(), False, False, 4)
        p.pack_start(_label("Языки", "pk-title"), False, False, 0)
        p.pack_start(_label("Между какими языками угадывать раскладку.", "pk-hint"), False, False, 0)
        langs_box = Gtk.Box(spacing=18)
        self._lang_checks = {}
        layout_langs = [self.sw.km.lang(g) for g in range(len(self.sw.km.layouts))]
        for lang in ("en", "ru", "uk"):
            cb = Gtk.CheckButton(label=LANG_NAMES[lang])
            enabled = lang in (cfg.get("languages") or [])
            if lang not in layout_langs:
                cb.set_sensitive(False)
                cb.set_tooltip_text("Нет такой раскладки в системе")
            elif lang not in self.sw.all_dicts:
                cb.set_sensitive(False)
                cb.set_tooltip_text(f"Нет словаря: sudo apt install {DICT_PACKAGES[lang]}")
            cb.set_active(enabled and cb.get_sensitive())
            cb.connect("toggled", self._langs_changed)
            self._lang_checks[lang] = cb
            langs_box.pack_start(cb, False, False, 0)
        p.pack_start(langs_box, False, False, 0)
        return p

    def _langs_changed(self, _cb):
        langs = [l for l, cb in self._lang_checks.items() if cb.get_active()]
        self.sw.set_option("languages", langs)

    # --- Клавиши -----------------------------------------------------------
    def _keys(self):
        p = _page()
        self._hotkey_label = Gtk.Label(label=self.sw.cfg.get("hotkey") or "—")
        self._hotkey_label.get_style_context().add_class("pk-key")
        change = Gtk.Button(label="Изменить…")
        change.connect("clicked", self._capture_hotkey)
        hk = Gtk.Box(spacing=10)
        hk.pack_start(self._hotkey_label, False, False, 0)
        hk.pack_start(change, False, False, 0)
        p.pack_start(_row("Исправить или отменить слово",
                          "Сразу после автоисправления — отменяет его и запоминает слово. "
                          "Иначе переводит последнее слово в другую раскладку.", hk), False, False, 0)
        p.pack_start(_row("Двойной Shift", "Два быстрых нажатия Shift — то же самое",
                          self._switch(self.sw.cfg.get("double_shift"),
                                       lambda v: self.sw.set_option("double_shift", v))),
                     False, False, 0)
        p.pack_start(_row("Shift + клавиша: перевести выделенное",
                          "Выделенный текст перепечатывается в другой раскладке",
                          self._switch(self.sw.cfg.get("selection_hotkey", True),
                                       lambda v: self.sw.set_option("selection_hotkey", v))),
                     False, False, 0)
        return p

    def _capture_hotkey(self, _btn):
        dlg = Gtk.Dialog(title="Новая клавиша", transient_for=self.get_toplevel(), modal=True)
        dlg.add_button("Отмена", Gtk.ResponseType.CANCEL)
        area = dlg.get_content_area()
        area.set_border_width(18)
        area.set_spacing(8)
        area.pack_start(_label("Нажми клавишу, которая будет исправлять слово.", "pk-title"), False, False, 0)
        area.pack_start(_label("Подойдут Pause, Scroll Lock, F1–F12, правый Ctrl и т.п. "
                               "Клавиши с буквами нельзя.", "pk-hint"), False, False, 0)
        err = _label("", "pk-hint")
        area.pack_start(err, False, False, 0)
        result = {}

        def on_key(_w, ev):
            name = self.sw.kc_name.get(ev.hardware_keycode, "")
            if name == "Escape":
                dlg.response(Gtk.ResponseType.CANCEL)
            elif not name or self.sw.km.is_text_key(ev.hardware_keycode) or name in (
                    "Shift_L", "Shift_R", "space", "Return", "Tab", "BackSpace"):
                err.set_text(f"«{name or ev.hardware_keycode}» не подходит — она печатает текст "
                             "или нужна для набора.")
            else:
                result["name"] = name
                dlg.response(Gtk.ResponseType.OK)
            return True

        dlg.connect("key-press-event", on_key)
        dlg.show_all()
        self.sw.suspended = True
        try:
            resp = dlg.run()
        finally:
            self.sw.suspended = False
            dlg.destroy()
        if resp == Gtk.ResponseType.OK and result.get("name"):
            self.sw.set_option("hotkey", result["name"])
            self._hotkey_label.set_text(result["name"])

    # --- Программы ---------------------------------------------------------
    def _apps(self):
        p = _page()
        p.pack_start(_label("В этих программах раскладка не исправляется "
                            "(менеджеры паролей, терминалы, игры).", "pk-hint"), False, False, 0)
        self._apps_list = Gtk.ListBox()
        self._apps_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self._apps_list.set_placeholder(_label("Список пуст", "pk-hint", xalign=0.5))
        sc = Gtk.ScrolledWindow()
        sc.set_min_content_height(170)
        sc.add(self._apps_list)
        frame = Gtk.Frame()
        frame.add(sc)
        p.pack_start(frame, True, True, 0)

        btns = Gtk.Box(spacing=8)
        pick = Gtk.Button(label="Выбрать окно мышью")
        pick.connect("clicked", self._pick_window)
        btns.pack_start(pick, False, False, 0)
        self._open_menu_btn = Gtk.MenuButton(label="Из открытых окон")
        self._open_menu_btn.connect("clicked", lambda *_: self._fill_open_menu())
        self._open_menu_btn.set_popup(Gtk.Menu())
        btns.pack_start(self._open_menu_btn, False, False, 0)
        p.pack_start(btns, False, False, 0)

        manual = Gtk.Box(spacing=8)
        self._app_entry = Gtk.Entry(placeholder_text="Класс окна (WM_CLASS), например KeePassXC")
        self._app_entry.connect("activate", lambda e: self._add_app(e.get_text()))
        add = Gtk.Button(label="Добавить")
        add.connect("clicked", lambda *_: self._add_app(self._app_entry.get_text()))
        manual.pack_start(self._app_entry, True, True, 0)
        manual.pack_start(add, False, False, 0)
        p.pack_start(manual, False, False, 0)
        self._pick_status = _label("", "pk-hint")
        p.pack_start(self._pick_status, False, False, 0)
        self._refresh_apps()
        return p

    def _refresh_apps(self):
        for ch in self._apps_list.get_children():
            self._apps_list.remove(ch)
        for app in self.sw.cfg.get("excluded_apps") or []:
            row = Gtk.Box(spacing=8)
            row.set_border_width(6)
            row.pack_start(_label(app, wrap=False), True, True, 0)
            rm = Gtk.Button.new_from_icon_name("edit-delete-symbolic", Gtk.IconSize.BUTTON)
            rm.set_tooltip_text("Убрать")
            rm.connect("clicked", lambda _b, a=app: self._remove_app(a))
            row.pack_end(rm, False, False, 0)
            self._apps_list.add(row)
        self._apps_list.show_all()

    def _add_app(self, name):
        name = (name or "").strip()
        apps = list(self.sw.cfg.get("excluded_apps") or [])
        if name and name not in apps:
            apps.append(name)
            self.sw.set_option("excluded_apps", apps)
            self._refresh_apps()
        self._app_entry.set_text("")

    def _remove_app(self, name):
        apps = [a for a in self.sw.cfg.get("excluded_apps") or [] if a != name]
        self.sw.set_option("excluded_apps", apps)
        self._refresh_apps()

    def _fill_open_menu(self):
        from .x11 import WindowTools
        menu = Gtk.Menu()
        for cls, title in WindowTools().open_windows():
            text = f"{cls} — {title}" if title else cls
            if len(text) > 70:
                text = text[:67] + "…"
            it = Gtk.MenuItem(label=text)
            it.connect("activate", lambda _i, c=cls: self._add_app(c))
            menu.append(it)
        menu.show_all()
        self._open_menu_btn.set_popup(menu)

    def _pick_window(self, btn):
        from .x11 import WindowTools
        btn.set_sensitive(False)
        self._pick_status.set_text("Кликни по нужному окну (любая клавиша — отмена)…")

        def work():
            try:
                cls = WindowTools().pick_window()
            except Exception as e:  # noqa: BLE001
                cls, err = None, str(e)
            else:
                err = None

            def done():
                btn.set_sensitive(True)
                if cls:
                    self._add_app(cls)
                    self._pick_status.set_text(f"Добавлено: {cls}")
                else:
                    self._pick_status.set_text(err or "Отменено")
                return False
            GLib.idle_add(done)

        threading.Thread(target=work, daemon=True).start()

    # --- Слова -------------------------------------------------------------
    def _words(self):
        p = _page()
        p.set_spacing(10)
        stack = Gtk.Stack()
        sw_ = Gtk.StackSwitcher(stack=stack, halign=Gtk.Align.CENTER)
        p.pack_start(sw_, False, False, 0)
        p.pack_start(stack, True, True, 0)
        stack.add_titled(self._exceptions_view(), "never", "Не исправлять")
        stack.add_titled(self._learned_view(), "always", "Всегда исправлять")
        return p

    def _word_table(self, columns):
        store_ = Gtk.ListStore(*[str] * len(columns))
        filt = store_.filter_new()
        tv = Gtk.TreeView(model=Gtk.TreeModelSort(model=filt))
        for i, title in enumerate(columns):
            r = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END)
            col = Gtk.TreeViewColumn(title, r, text=i)
            col.set_sort_column_id(i)
            col.set_expand(True)
            tv.append_column(col)
        sc = Gtk.ScrolledWindow()
        sc.set_min_content_height(180)
        sc.add(tv)
        return store_, filt, tv, sc

    def _search_box(self, filt, placeholder):
        e = Gtk.SearchEntry(placeholder_text=placeholder)
        state = {"q": ""}
        filt.set_visible_func(lambda m, it, _d: state["q"] in (m[it][0] or "").lower()
                              or state["q"] in (m[it][1] if m.get_n_columns() > 1 else "").lower())

        def changed(w):
            state["q"] = w.get_text().strip().lower()
            filt.refilter()
        e.connect("search-changed", changed)
        return e

    def _selected_first(self, tv):
        model, it = tv.get_selection().get_selected()
        return model[it][0] if it else None

    def _exceptions_view(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.pack_start(_label("Эти слова программа оставляет как есть. Сюда попадает то, "
                              "что ты отменил клавишей исправления.", "pk-hint"), False, False, 0)
        self._ex_store, filt, tv, sc = self._word_table(["Слово (как набрано)"])
        box.pack_start(self._search_box(filt, "Поиск"), False, False, 0)
        box.pack_start(sc, True, True, 0)
        bar = Gtk.Box(spacing=8)
        entry = Gtk.Entry(placeholder_text="Слово, например qwerty")
        add = Gtk.Button(label="Добавить")
        rm = Gtk.Button(label="Удалить выбранное")

        def do_add(*_):
            w = entry.get_text().strip()
            if w:
                self.sw.add_exception(w)
                entry.set_text("")
                self._refresh_exceptions()

        def do_rm(*_):
            w = self._selected_first(tv)
            if w:
                self.sw.remove_exception(w)
                self._refresh_exceptions()
        entry.connect("activate", do_add)
        add.connect("clicked", do_add)
        rm.connect("clicked", do_rm)
        bar.pack_start(entry, True, True, 0)
        bar.pack_start(add, False, False, 0)
        bar.pack_start(rm, False, False, 0)
        box.pack_start(bar, False, False, 0)
        self._refresh_exceptions()
        return box

    def _refresh_exceptions(self):
        self._ex_store.clear()
        for w in sorted(self.sw.det.exceptions):
            self._ex_store.append([w])

    def _learned_view(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.pack_start(_label("Эти слова программа исправляет всегда. Сюда попадает то, "
                              "что ты перевёл вручную.", "pk-hint"), False, False, 0)
        self._le_store, filt, tv, sc = self._word_table(["Набрано", "Станет", "Язык"])
        box.pack_start(self._search_box(filt, "Поиск"), False, False, 0)
        box.pack_start(sc, True, True, 0)
        bar = Gtk.Box(spacing=8)
        entry = Gtk.Entry(placeholder_text="Как должно быть: приветик")
        lang = Gtk.ComboBoxText()
        for l in ("ru", "uk", "en"):
            if l in self.sw.all_dicts or l == "en":
                lang.append(l, LANG_NAMES[l])
        lang.set_active(0)
        add = Gtk.Button(label="Добавить")
        rm = Gtk.Button(label="Удалить выбранное")
        msg = _label("", "pk-hint")

        def do_add(*_):
            w = entry.get_text().strip()
            if not w:
                return
            pair = self.sw.typed_form(w, lang.get_active_id())
            if not pair:
                msg.set_text("Это слово нельзя набрать в выбранной раскладке.")
                return
            self.sw.learn(*pair)
            msg.set_text(f"Теперь «{pair[0]}» будет исправляться на «{w}».")
            entry.set_text("")
            self._refresh_learned()

        def do_rm(*_):
            w = self._selected_first(tv)
            if w:
                self.sw.learn(w, None)
                self._refresh_learned()
        entry.connect("activate", do_add)
        add.connect("clicked", do_add)
        rm.connect("clicked", do_rm)
        bar.pack_start(entry, True, True, 0)
        bar.pack_start(lang, False, False, 0)
        bar.pack_start(add, False, False, 0)
        box.pack_start(bar, False, False, 0)
        bottom = Gtk.Box(spacing=8)
        bottom.pack_start(msg, True, True, 0)
        bottom.pack_end(rm, False, False, 0)
        box.pack_start(bottom, False, False, 0)
        self._refresh_learned()
        return box

    def _refresh_learned(self):
        self._le_store.clear()
        km = self.sw.km
        for typed, lang in sorted(self.sw.det.learned.items()):
            result = typed
            src = None
            for g in range(len(km.layouts)):
                if km.lang(g) != lang:
                    try:
                        keys = km.keys_for(typed, g)
                    except KeyError:
                        continue
                    src = keys
                    break
            if src is not None and km.group_for(lang) is not None:
                result = km.render(src, km.group_for(lang))
            self._le_store.append([typed, result, LANG_NAMES.get(lang, lang)])

    # --- Буфер обмена -----------------------------------------------------
    def _clipboard(self):
        p = _page()
        cfg = self.sw.cfg
        p.pack_start(_row("История буфера обмена",
                          "Скопированный текст запоминается.",
                          self._switch(cfg.get("clip_history", True),
                                       lambda v: self.sw.set_option("clip_history", v))), False, False, 0)
        p.pack_start(_row("Сохранять после перезагрузки",
                          "История пишется в ~/.local/share/qwertsuken/clipboard.json, доступный "
                          "только тебе. Выключишь — файл удаляется, история живёт только в памяти.",
                          self._switch(cfg.get("clip_persist", True),
                                       lambda v: self.sw.set_option("clip_persist", v))), False, False, 0)
        p.pack_start(_row("Запоминать выделенный текст",
                          "Выделенное мышью или клавиатурой тоже попадает в историю. "
                          "Сам буфер обмена не меняется — Ctrl+V работает как обычно.",
                          self._switch(cfg.get("clip_selections", True),
                                       lambda v: self.sw.set_option("clip_selections", v))), False, False, 0)

        self._clip_key = Gtk.Label(label=self._accel_label(cfg.get("clip_hotkey") or "<Super>v"))
        self._clip_key.get_style_context().add_class("pk-key")
        change = Gtk.Button(label="Изменить…")
        change.connect("clicked", self._capture_clip_hotkey)
        hk = Gtk.Box(spacing=10)
        hk.pack_start(self._clip_key, False, False, 0)
        hk.pack_start(change, False, False, 0)
        p.pack_start(_row("Открыть историю", "Окно появляется у курсора мыши. Выбранное "
                          "вставляется туда, где ты печатал.", hk), False, False, 0)

        size = Gtk.SpinButton.new_with_range(5, 200, 5)
        size.set_value(int(cfg.get("clip_size", 50)))
        size.connect("value-changed", lambda w: self.sw.set_option("clip_size", int(w.get_value())))
        p.pack_start(_row("Сколько записей помнить", None, size), False, False, 0)

        p.pack_start(Gtk.Separator(), False, False, 4)
        bottom = Gtk.Box(spacing=8)
        self._clip_count = _label("", "pk-hint")
        bottom.pack_start(self._clip_count, True, True, 0)
        clear = Gtk.Button(label="Очистить историю")
        clear.connect("clicked", self._clear_clip)
        bottom.pack_end(clear, False, False, 0)
        p.pack_start(bottom, False, False, 0)
        p.pack_start(_label("Пароли из менеджеров паролей и текст из программ-исключений "
                            "(вкладка «Программы») в историю не попадают.", "pk-hint"), False, False, 0)
        if self.sw.clip:
            self.sw.clip.listeners.append(lambda: GLib.idle_add(self._update_clip_count))
        self._update_clip_count()
        return p

    @staticmethod
    def _accel_label(accel):
        key, mods = Gtk.accelerator_parse(accel)
        return Gtk.accelerator_get_label(key, mods) if key else accel

    def _update_clip_count(self):
        n = len(self.sw.clip.history.items) if self.sw.clip else 0
        self._clip_count.set_text(f"Сейчас в истории: {n}")
        return False

    def _clear_clip(self, *_):
        if self.sw.clip:
            self.sw.clip.history.clear()
            self.sw.clip._changed()
            self.sw.clip.save_now()     # стереть и с диска сразу
        self._update_clip_count()

    def _capture_clip_hotkey(self, _btn):
        dlg = Gtk.Dialog(title="Клавиша истории буфера", transient_for=self.get_toplevel(), modal=True)
        dlg.add_button("Отмена", Gtk.ResponseType.CANCEL)
        area = dlg.get_content_area()
        area.set_border_width(18)
        area.set_spacing(8)
        area.pack_start(_label("Нажми сочетание клавиш, например Super+V или Ctrl+Alt+H.", "pk-title"),
                        False, False, 0)
        area.pack_start(_label("Нужна хотя бы одна из клавиш Super, Ctrl или Alt.", "pk-hint"), False, False, 0)
        err = _label("", "pk-hint")
        area.pack_start(err, False, False, 0)
        result = {}

        def on_key(_w, ev):
            name = self.sw.kc_name.get(ev.hardware_keycode, "")
            if name == "Escape":
                dlg.response(Gtk.ResponseType.CANCEL)
                return True
            if name.startswith(("Shift", "Control", "Alt", "Super", "Meta", "ISO_Level3")):
                return True        # ждём основную клавишу
            super_on = bool(ev.state & (Gdk.ModifierType.SUPER_MASK | Gdk.ModifierType.MOD4_MASK))
            mods = ev.state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.MOD1_MASK
                               | Gdk.ModifierType.SHIFT_MASK)
            if super_on:
                mods |= Gdk.ModifierType.SUPER_MASK
            if not (super_on or mods & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.MOD1_MASK)):
                err.set_text("Нужна клавиша Super, Ctrl или Alt.")
                return True
            # имя клавиши в латинской раскладке, чтобы сочетание работало в любой
            keyval = Gdk.keyval_from_name(name) if name else ev.keyval
            result["accel"] = Gtk.accelerator_name(keyval, mods)
            dlg.response(Gtk.ResponseType.OK)
            return True

        dlg.connect("key-press-event", on_key)
        dlg.show_all()
        if self.sw.clip:
            self.sw.clip.rebind(suspend=True)
        self.sw.suspended = True
        try:
            resp = dlg.run()
        finally:
            self.sw.suspended = False
            dlg.destroy()
        if resp == Gtk.ResponseType.OK and result.get("accel"):
            self.sw.set_option("clip_hotkey", result["accel"])
            self._clip_key.set_text(self._accel_label(result["accel"]))
        elif self.sw.clip:
            self.sw.clip.rebind()

    # --- Журнал ------------------------------------------------------------
    def _about(self):
        p = _page()
        head = Gtk.Box(spacing=12)
        head.pack_start(Gtk.Image.new_from_pixbuf(
            GdkPixbuf.Pixbuf.new_from_file_at_size(store.ICON, 48, 48)), False, False, 0)
        names = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
        names.pack_start(_label("Qwertsuken", "pk-title"), False, False, 0)
        from . import __version__
        names.pack_start(_label(f"QWERTY + ЙЦУКЕН · версия {__version__}", "pk-hint"), False, False, 0)
        head.pack_start(names, False, False, 0)
        p.pack_start(head, False, False, 0)
        p.pack_start(_label("Автопереключатель раскладки для Linux (X11).", "pk-hint"), False, False, 0)
        layouts = ", ".join(self.sw.km.layouts)
        dicts = ", ".join(LANG_NAMES.get(l, l) for l in sorted(self.sw.all_dicts))
        p.pack_start(_label(f"Раскладки: {layouts}\nСловари: {dicts}"), False, False, 0)
        p.pack_start(_row("Записывать решения в журнал",
                          "Для поиска ошибок: какое слово и почему исправлено. В журнал попадут "
                          "набранные слова — включай ненадолго. Без этого пишутся только "
                          "служебные сообщения.",
                          self._switch(self.sw.cfg.get("log_words", False),
                                       lambda v: self.sw.set_option("log_words", v))), False, False, 0)
        b1 = Gtk.Button(label="Открыть журнал")
        b1.connect("clicked", lambda *_: self._open(store.LOG_FILE))
        b2 = Gtk.Button(label="Папка настроек")
        b2.connect("clicked", lambda *_: self._open(store.CONFIG_DIR))
        row = Gtk.Box(spacing=8)
        row.pack_start(b1, False, False, 0)
        row.pack_start(b2, False, False, 0)
        p.pack_start(row, False, False, 0)
        return p

    @staticmethod
    def _open(path):
        if not os.path.exists(path):
            return
        try:
            subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass


_window = None


def show_settings(sw):
    """Открыть окно настроек (одно на процесс)."""
    global _window
    if _window is not None:
        _window.present()
        return _window
    win = Gtk.Window(title="Qwertsuken — настройки")
    win.set_default_size(680, 500)
    win.set_icon_from_file(store.ICON)
    win.add(SettingsPanel(sw))

    def closed(*_):
        global _window
        _window = None
    win.connect("destroy", closed)
    win.show_all()
    _window = win
    return win
