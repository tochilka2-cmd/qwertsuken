"""Qwertsuken для Windows: трей, окно настроек, история буфера обмена (Tkinter + pystray)."""
import argparse
import os
import queue
import socket
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

from .. import __version__, store
from ..cliphistory import COPY, History
from . import api
from .engine import WinSwitcher, accel_label

PORT_FILE = os.path.join(store.CONFIG_DIR, "instance.port")
FONT = ("Segoe UI", 10)
FONT_TITLE = ("Segoe UI", 11, "bold")
HINT = ("Segoe UI", 9)


# --- одна копия программы -----------------------------------------------------------
def ask_running_instance(command):
    for _ in range(20):
        try:
            with open(PORT_FILE) as f:
                port = int(f.read().strip())
            with socket.create_connection(("127.0.0.1", port), timeout=2) as s:
                s.sendall(command + b"\n")
            return True
        except (OSError, ValueError):
            time.sleep(0.5)
    return False


def listen_commands(handlers):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(2)
    os.makedirs(store.CONFIG_DIR, exist_ok=True)
    with open(PORT_FILE, "w") as f:
        f.write(str(srv.getsockname()[1]))

    def loop():
        while True:
            conn, _ = srv.accept()
            with conn:
                conn.settimeout(2)
                try:
                    h = handlers.get(conn.recv(64).strip())
                    if h:
                        h()
                except OSError:
                    pass
    threading.Thread(target=loop, name="commands", daemon=True).start()


# --- приложение ----------------------------------------------------------------------
class App:
    def __init__(self, sw):
        self.sw = sw
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("Qwertsuken")
        try:
            ttk.Style().theme_use("vista")
        except tk.TclError:
            pass
        self._set_icon(self.root)
        self.ui = queue.Queue()
        self.settings_win = None
        self.history = History(int(sw.cfg.get("clip_size", 50)))
        if self.clip_persist:
            self.history.load(store.CLIP_FILE)
        self.clip_listeners = []
        self._save_job = None
        self._clip_seq = api.clipboard_seq()
        self.popup = None
        sw.on_clip_hotkey = lambda: self.call(self.show_popup)
        sw.option_listeners.append(lambda k, v: self.call(lambda: self._on_option(k, v)))
        self.tray = None
        self._refresh_tray = None
        self.layout = self._current_layout()

    # потокобезопасный вызов в окне
    def call(self, fn):
        self.ui.put(fn)

    def _poll(self):
        try:
            while True:
                self.ui.get_nowait()()
        except queue.Empty:
            pass
        self._watch_clipboard()
        self._watch_layout()
        self.root.after(100, self._poll)

    def _set_icon(self, win):
        try:
            self._icon_img = tk.PhotoImage(file=store.ICON_PNG)
            win.iconphoto(True, self._icon_img)
        except tk.TclError:
            pass

    def run(self, show_settings=False):
        self._start_tray()
        if show_settings:
            self.show_settings()
        self.root.after(100, self._poll)
        self.root.mainloop()
        self.save_history()
        if self.tray:
            self.tray.stop()

    def quit(self):
        self.root.quit()

    # --- трей ------------------------------------------------------------------
    def _start_tray(self):
        try:
            import pystray
            from PIL import Image
        except ImportError as e:
            print("qwertsuken: трей недоступен:", e, flush=True)
            return
        sw, images = self.sw, {}

        def image():
            path = store.layout_icon(self.layout, sw.enabled, "png")
            if path not in images:
                images[path] = Image.open(path)
            return images[path]

        def toggle(icon, item):
            sw.set_enabled(not sw.enabled)

        menu = pystray.Menu(
            pystray.MenuItem("Автопереключение", toggle, checked=lambda i: sw.enabled, default=True),
            pystray.MenuItem(lambda i: "История буфера — " + accel_label(sw.cfg.get("clip_hotkey")),
                             lambda i, it: self.call(self.show_popup),
                             visible=lambda i: bool(sw.cfg.get("clip_history", True))),
            pystray.MenuItem("Настройки…", lambda i, it: self.call(self.show_settings)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Выход", lambda i, it: self.call(self.quit)),
        )
        self.tray = pystray.Icon("qwertsuken", image(), "Qwertsuken", menu)

        def refresh():
            self.tray.icon = image()
            self.tray.title = ("Qwertsuken — " + ("включён" if sw.enabled else "выключен")
                               + ", раскладка: " + store.LAYOUT_NAMES.get(self.layout, "неизвестна"))
            self.tray.update_menu()
        self._refresh_tray = refresh
        sw.listeners.append(refresh)
        threading.Thread(target=self.tray.run, name="tray", daemon=True).start()

    def _current_layout(self):
        """Раскладка активного окна: us, ru, ua… (None — незнакомая)."""
        g = self.sw.km.group_of(api.window_hkl())
        return self.sw.km.layouts[g] if g is not None else None

    def _watch_layout(self):
        if not api.foreground():
            return                  # окна как раз переключаются
        layout = self._current_layout()
        if layout != self.layout:
            self.layout = layout
            if self._refresh_tray:
                self._refresh_tray()

    # --- история буфера ---------------------------------------------------------
    @property
    def clip_on(self):
        return bool(self.sw.cfg.get("clip_history", True))

    @property
    def clip_persist(self):
        return self.clip_on and bool(self.sw.cfg.get("clip_persist", True))

    def _watch_clipboard(self):
        seq = api.clipboard_seq()
        if seq == self._clip_seq:
            return
        self._clip_seq = seq
        # своё (перевод выделения, вставка из истории) в историю не пишем
        if not self.clip_on or time.monotonic() < self.sw.clip_ignore_until:
            return
        if self.sw.excluded():
            return
        text = api.clipboard_text(check_private=True)
        if text and self.history.add(text, COPY):
            self._history_changed()

    def _history_changed(self):
        if self.clip_persist:
            if self._save_job:
                self.root.after_cancel(self._save_job)
            self._save_job = self.root.after(2000, self.save_history)
        for cb in list(self.clip_listeners):
            cb()

    def save_history(self):
        self._save_job = None
        if self.clip_persist:
            try:
                self.history.save(store.CLIP_FILE)
            except OSError as e:
                print("qwertsuken: не удалось сохранить историю буфера:", e, flush=True)

    def _forget_history_file(self):
        try:
            os.remove(store.CLIP_FILE)
        except OSError:
            pass

    def _on_option(self, key, value):
        if key == "clip_size":
            self.history.resize(value)
            self._history_changed()
        if key == "clip_history" and not value:
            self.history.clear()
            self._history_changed()
        if key in ("clip_history", "clip_persist"):
            if self.clip_persist:
                self.save_history()
            else:
                self._forget_history_file()

    def show_popup(self):
        if not self.clip_on:
            return
        if self.popup is None:
            self.popup = HistoryPopup(self)
        self.popup.open(api.foreground())

    # --- настройки ---------------------------------------------------------------
    def show_settings(self):
        if self.settings_win and self.settings_win.winfo_exists():
            self.settings_win.deiconify()
            self.settings_win.lift()
            self.settings_win.focus_force()
            return
        self.settings_win = SettingsWindow(self)


class HistoryPopup:
    def __init__(self, app):
        self.app = app
        self.target = None
        w = self.win = tk.Toplevel(app.root)
        w.withdraw()
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        frame = ttk.Frame(w, padding=8, relief="solid", borderwidth=1)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="История буфера  ·  Enter или 1–9 — вставить, Del — удалить, Esc — закрыть",
                  font=HINT).pack(anchor="w")
        self.query = tk.StringVar()
        self.entry = ttk.Entry(frame, textvariable=self.query, font=FONT)
        self.entry.pack(fill="x", pady=(6, 6))
        self.query.trace_add("write", lambda *_: self.refill())
        self.list = tk.Listbox(frame, font=FONT, height=12, width=60, activestyle="none",
                               exportselection=False)
        self.list.pack(fill="both", expand=True)
        self.shown = []
        for wid in (self.entry, self.list):
            wid.bind("<Key>", self._on_key)
        self.list.bind("<Double-Button-1>", lambda e: self.choose(self.selected()))
        w.bind("<FocusOut>", self._focus_out)

    def refill(self):
        self.list.delete(0, "end")
        self.shown = self.app.history.search(self.query.get())
        for n, (_i, item) in enumerate(self.shown):
            mark = f"{n + 1}  " if n < 9 else "   "
            self.list.insert("end", mark + item.preview(80))
        if self.shown:
            self.list.selection_set(0)
            self.list.activate(0)

    def open(self, target):
        self.target = target
        self.query.set("")
        self.refill()
        x, y = api.cursor_pos()
        self.win.geometry(f"+{max(0, x - 40)}+{max(0, y - 20)}")
        self.win.deiconify()
        self.win.lift()
        self.win.update_idletasks()
        try:
            api.user32.SetForegroundWindow(int(self.win.frame(), 16))
        except (tk.TclError, ValueError):
            pass
        self.win.focus_force()
        self.entry.focus_set()

    def close(self):
        self.win.withdraw()

    def _focus_out(self, _e):
        self.win.after(150, lambda: self.win.focus_get() is None and self.close())

    def selected(self):
        sel = self.list.curselection()
        return sel[0] if sel else None

    def choose(self, n):
        if n is None or not 0 <= n < len(self.shown):
            return
        text = self.shown[n][1].text
        self.close()
        target = self.target
        threading.Thread(target=self.app.sw.paste_text, args=(text, target), daemon=True).start()

    def _move(self, d):
        n = self.selected()
        n = 0 if n is None else max(0, min(len(self.shown) - 1, n + d))
        self.list.selection_clear(0, "end")
        self.list.selection_set(n)
        self.list.activate(n)
        self.list.see(n)

    def _on_key(self, e):
        k = e.keysym
        if k == "Escape":
            self.close()
            return "break"
        if k in ("Return", "KP_Enter"):
            self.choose(self.selected())
            return "break"
        if k in ("Down", "Up"):
            self._move(1 if k == "Down" else -1)
            return "break"
        if k == "Delete" and not self.query.get():
            n = self.selected()
            if n is not None:
                self.app.history.remove(self.shown[n][0])
                self.app._history_changed()
                self.refill()
            return "break"
        if not self.query.get() and len(e.char) == 1 and e.char in "123456789":
            self.choose(int(e.char) - 1)
            return "break"
        return None


# --- окно настроек --------------------------------------------------------------------
def _row(parent, title, hint=None):
    f = ttk.Frame(parent)
    f.pack(fill="x", pady=4)
    left = ttk.Frame(f)
    left.pack(side="left", fill="x", expand=True)
    ttk.Label(left, text=title, font=FONT).pack(anchor="w")
    if hint:
        ttk.Label(left, text=hint, font=HINT, foreground="#666", wraplength=430,
                  justify="left").pack(anchor="w")
    right = ttk.Frame(f)
    right.pack(side="right")
    return right


class SettingsWindow(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root)
        self.app, self.sw = app, app.sw
        self.title("Qwertsuken — настройки")
        self.geometry("680x540")
        self.minsize(600, 460)
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=8, pady=8)
        for title, build in (("Основное", self._main), ("Клавиши", self._keys),
                             ("Программы", self._apps), ("Слова", self._words),
                             ("Буфер обмена", self._clipboard), ("О программе", self._about)):
            page = ttk.Frame(nb, padding=14)
            build(page)
            nb.add(page, text=title)
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.lift()
        self.focus_force()

    def _check(self, parent, value, on_change):
        var = tk.BooleanVar(value=bool(value))
        ttk.Checkbutton(parent, variable=var, command=lambda: on_change(var.get())).pack()
        return var

    # Основное
    def _main(self, p):
        cfg = self.sw.cfg
        self._check(_row(p, "Автопереключение раскладки", "Исправлять слова, набранные не в той раскладке"),
                    self.sw.enabled, self.sw.set_enabled)
        self._check(_row(p, "Запускать при входе в Windows"), store.autostart_enabled(), store.set_autostart)
        self._check(_row(p, "Щелчок при исправлении", "Короткий звук, когда слово исправлено"),
                    cfg.get("sound"), lambda v: self.sw.set_option("sound", v))
        self._check(_row(p, "Исправлять опечатки", "«првиет» → «привет»: переставленные, пропущенные, "
                         "лишние буквы и соседняя клавиша. Только слова от 5 строчных букв и только "
                         "если вариант один. Отмена — клавишей исправления."),
                    cfg.get("spellcheck", True), lambda v: self.sw.set_option("spellcheck", v))
        ttk.Separator(p).pack(fill="x", pady=8)
        ttk.Label(p, text="Языки", font=FONT_TITLE).pack(anchor="w")
        ttk.Label(p, text="Между какими языками угадывать раскладку. Раскладки должны быть "
                  "добавлены в Windows (Параметры → Время и язык → Язык).", font=HINT,
                  wraplength=600, justify="left").pack(anchor="w", pady=(0, 6))
        langs = ttk.Frame(p)
        langs.pack(anchor="w")
        self._lang_vars = {}
        for code, name in (("en", "Английский"), ("ru", "Русский"), ("uk", "Украинский")):
            have = self.sw.km.group_for(code) is not None and code in self.sw.all_dicts
            var = tk.BooleanVar(value=code in (cfg.get("languages") or []))
            cb = ttk.Checkbutton(langs, text=name + ("" if have else " (нет раскладки)"), variable=var,
                                 command=self._langs_changed)
            cb.pack(side="left", padx=(0, 16))
            self._lang_vars[code] = var

    def _langs_changed(self):
        self.sw.set_option("languages", [c for c, v in self._lang_vars.items() if v.get()])

    # Клавиши
    def _keys(self, p):
        cfg = self.sw.cfg
        r = _row(p, "Клавиша исправления", "Исправить или отменить последнее слово. "
                 "Если слова нет — переключить раскладку.")
        self._hotkey_label = ttk.Label(r, text=cfg.get("hotkey") or "Pause", font=FONT_TITLE, width=12,
                                       anchor="center")
        self._hotkey_label.pack(side="left", padx=6)
        ttk.Button(r, text="Изменить…", command=self._capture_hotkey).pack(side="left")
        self._check(_row(p, "Двойной Shift", "Два быстрых нажатия Shift — то же, что клавиша исправления"),
                    cfg.get("double_shift"), lambda v: self.sw.set_option("double_shift", v))
        self._check(_row(p, "Shift + клавиша исправления", "Перевести выделенный текст в другую раскладку"),
                    cfg.get("selection_hotkey", True), lambda v: self.sw.set_option("selection_hotkey", v))

    def _capture_hotkey(self):
        def done(name):
            self.sw.set_option("hotkey", name)
            self._hotkey_label.config(text=name)
        KeyCapture(self, "Клавиша исправления",
                   "Нажми клавишу: Pause, Scroll Lock, Insert, F1–F24, правый Ctrl или Alt…",
                   combo=False, on_done=done)

    # Программы
    def _apps(self, p):
        ttk.Label(p, text="В этих программах раскладка не исправляется и история буфера не пишется.",
                  font=HINT, wraplength=600, justify="left").pack(anchor="w")
        self._apps_list = tk.Listbox(p, font=FONT, height=10)
        self._apps_list.pack(fill="both", expand=True, pady=6)
        for a in self.sw.cfg.get("excluded_apps") or []:
            self._apps_list.insert("end", a)
        bar = ttk.Frame(p)
        bar.pack(fill="x")
        self._app_entry = ttk.Entry(bar, font=FONT)
        self._app_entry.pack(side="left", fill="x", expand=True)
        self._app_entry.insert(0, "")
        ttk.Button(bar, text="Добавить", command=lambda: self._add_app(self._app_entry.get())).pack(side="left", padx=4)
        ttk.Button(bar, text="Выбрать окно…", command=self._pick_app).pack(side="left", padx=4)
        ttk.Button(bar, text="Удалить", command=self._remove_app).pack(side="left")
        ttk.Label(p, text="Имя программы, например keepass.exe. «Выбрать окно…»: через 3 секунды "
                  "запомнится программа, окно которой будет активным.", font=HINT, wraplength=600,
                  justify="left").pack(anchor="w", pady=(6, 0))

    def _apps_save(self):
        self.sw.set_option("excluded_apps", list(self._apps_list.get(0, "end")))

    def _add_app(self, name):
        name = name.strip().lower()
        if name and name not in self._apps_list.get(0, "end"):
            self._apps_list.insert("end", name)
            self._apps_save()
        self._app_entry.delete(0, "end")

    def _remove_app(self):
        for i in reversed(self._apps_list.curselection()):
            self._apps_list.delete(i)
        self._apps_save()

    def _pick_app(self):
        def grab():
            exe = api.window_exe()
            if exe and exe not in ("python.exe", "pythonw.exe", "qwertsuken.exe"):
                self._add_app(exe)
            self.deiconify()
        self.iconify()
        self.after(3000, grab)

    # Слова
    def _words(self, p):
        nb = ttk.Notebook(p)
        nb.pack(fill="both", expand=True)
        for title, hint, kind in (
                ("Не исправлять", "Эти слова программа оставляет как есть. Сюда попадает то, что ты "
                 "отменил клавишей исправления.", "exc"),
                ("Всегда исправлять", "Эти слова программа всегда переводит в указанный язык.", "learn")):
            f = ttk.Frame(nb, padding=8)
            nb.add(f, text=title)
            ttk.Label(f, text=hint, font=HINT, wraplength=600, justify="left").pack(anchor="w")
            lb = tk.Listbox(f, font=FONT, height=10, selectmode="extended")
            lb.pack(fill="both", expand=True, pady=6)
            bar = ttk.Frame(f)
            bar.pack(fill="x")
            ent = ttk.Entry(bar, font=FONT)
            ent.pack(side="left", fill="x", expand=True)
            ttk.Button(bar, text="Добавить", command=lambda k=kind, e=ent, l=lb: self._word_add(k, e, l)).pack(side="left", padx=4)
            ttk.Button(bar, text="Удалить выбранное", command=lambda k=kind, l=lb: self._word_del(k, l)).pack(side="left")
            self._word_fill(kind, lb)

    def _word_fill(self, kind, lb):
        lb.delete(0, "end")
        names = {"en": "английский", "ru": "русский", "uk": "украинский"}
        if kind == "exc":
            for w in sorted(self.sw.det.exceptions):
                lb.insert("end", w)
        else:
            for w, lang in sorted(self.sw.det.learned.items()):
                lb.insert("end", f"{w}  →  {names.get(lang, lang)}")

    def _word_add(self, kind, ent, lb):
        word = ent.get().strip()
        if not word:
            return
        if kind == "exc":
            self.sw.add_exception(word)
        else:
            # слово пишут так, как оно должно получиться: «привет» или «hello»
            lang = "en" if word[0].isascii() else (self.sw.det.last_cyr or "ru")
            pair = self.sw.typed_form(word, lang)
            if not pair:
                messagebox.showinfo("Qwertsuken", "Это слово нельзя набрать на клавиатуре.", parent=self)
                return
            self.sw.learn(*pair)
        ent.delete(0, "end")
        self._word_fill(kind, lb)

    def _word_del(self, kind, lb):
        for i in lb.curselection():
            text = lb.get(i).split("  →  ")[0]
            if kind == "exc":
                self.sw.remove_exception(text)
            else:
                self.sw.learn(text, None)
        self._word_fill(kind, lb)

    # Буфер обмена
    def _clipboard(self, p):
        cfg = self.sw.cfg
        self._check(_row(p, "История буфера обмена", "Скопированный текст запоминается."),
                    cfg.get("clip_history", True), lambda v: self.sw.set_option("clip_history", v))
        self._check(_row(p, "Сохранять после перезагрузки",
                         "История пишется в файл clipboard.json в папке настроек. Выключишь — "
                         "файл удаляется, история живёт только в памяти."),
                    cfg.get("clip_persist", True), lambda v: self.sw.set_option("clip_persist", v))
        r = _row(p, "Открыть историю", "Сочетание клавиш для окна истории. Win+V в Windows занято "
                 "её собственной историей буфера.")
        self._clip_label = ttk.Label(r, text=accel_label(cfg.get("clip_hotkey")), font=FONT_TITLE,
                                     width=14, anchor="center")
        self._clip_label.pack(side="left", padx=6)
        ttk.Button(r, text="Изменить…", command=self._capture_clip).pack(side="left")
        r = _row(p, "Сколько записей помнить")
        var = tk.IntVar(value=int(cfg.get("clip_size", 50)))
        sb = ttk.Spinbox(r, from_=5, to=200, increment=5, width=6, textvariable=var,
                         command=lambda: self.sw.set_option("clip_size", int(var.get())))
        sb.pack()
        ttk.Separator(p).pack(fill="x", pady=8)
        bar = ttk.Frame(p)
        bar.pack(fill="x")
        self._clip_count = ttk.Label(bar, font=HINT)
        self._clip_count.pack(side="left")
        ttk.Button(bar, text="Очистить историю", command=self._clear_clip).pack(side="right")
        ttk.Label(p, text="Пароли из менеджеров паролей и текст из программ-исключений в историю "
                  "не попадают.", font=HINT, wraplength=600, justify="left").pack(anchor="w", pady=(8, 0))
        self.app.clip_listeners.append(self._update_count)
        self._update_count()

    def _update_count(self):
        if self.winfo_exists():
            self._clip_count.config(text=f"Сейчас в истории: {len(self.app.history.items)}")

    def _clear_clip(self):
        self.app.history.clear()
        self.app._history_changed()
        self.app.save_history()

    def _capture_clip(self):
        old = self.sw.cfg.get("clip_hotkey")
        self.sw.hook.unregister_hotkey(self.sw.HOTKEY_CLIP)

        def done(accel):
            if accel is None:
                self.sw.bind_clip_hotkey()
                return
            self.sw.set_option("clip_hotkey", accel)
            if not self.sw.bind_clip_hotkey():
                messagebox.showwarning("Qwertsuken", f"Сочетание {accel_label(accel)} занято другой "
                                       "программой. Возвращаю прежнее.", parent=self)
                self.sw.set_option("clip_hotkey", old)
                accel = old
            self._clip_label.config(text=accel_label(accel))
        KeyCapture(self, "Сочетание для истории буфера",
                   "Нажми сочетание, например Ctrl+Shift+V или Win+Shift+V. "
                   "Нужна хотя бы одна из клавиш Ctrl, Alt или Win.", combo=True, on_done=done)

    # О программе
    def _about(self, p):
        try:
            self._about_img = tk.PhotoImage(file=store.ICON_PNG).subsample(4, 4)
            ttk.Label(p, image=self._about_img).pack(anchor="w")
        except tk.TclError:
            pass
        ttk.Label(p, text=f"Qwertsuken {__version__}", font=FONT_TITLE).pack(anchor="w", pady=(6, 0))
        ttk.Label(p, text="Автопереключатель раскладки EN ↔ RU/UA и история буфера обмена.",
                  font=FONT).pack(anchor="w")
        ttk.Label(p, text=f"Раскладки: {', '.join(self.sw.km.layouts)}\n"
                  f"Словари: {', '.join(sorted(self.sw.all_dicts))}", font=FONT,
                  justify="left").pack(anchor="w", pady=8)
        self._check(_row(p, "Записывать решения в журнал", "Для поиска ошибок: какое слово и почему "
                         "исправлено. В журнал попадут набранные слова — включай ненадолго."),
                    self.sw.cfg.get("log_words", False), lambda v: self.sw.set_option("log_words", v))
        bar = ttk.Frame(p)
        bar.pack(anchor="w", pady=8)
        ttk.Button(bar, text="Открыть журнал", command=lambda: _open(store.LOG_FILE)).pack(side="left")
        ttk.Button(bar, text="Папка настроек", command=lambda: _open(store.CONFIG_DIR)).pack(side="left", padx=6)
        ttk.Label(p, text="https://github.com/tochilka2-cmd/qwertsuken", font=HINT).pack(anchor="w")


def _open(path):
    try:
        os.startfile(path)
    except OSError as e:
        messagebox.showinfo("Qwertsuken", f"Не открылось: {e}")


class KeyCapture(tk.Toplevel):
    """Диалог «нажми клавишу» (combo=False) или «нажми сочетание» (combo=True)."""

    MODS = (("Control", api.VK_CONTROL), ("Alt", api.VK_MENU), ("Shift", api.VK_SHIFT))

    def __init__(self, parent, title, hint, combo, on_done):
        super().__init__(parent)
        self.combo, self.on_done, self.result = combo, on_done, None
        self.title(title)
        self.resizable(False, False)
        self.transient(parent)
        f = ttk.Frame(self, padding=18)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text=hint, font=FONT, wraplength=380, justify="left").pack(anchor="w")
        self.err = ttk.Label(f, text="", font=HINT, foreground="#b00")
        self.err.pack(anchor="w", pady=(8, 0))
        ttk.Button(f, text="Отмена", command=self._cancel).pack(anchor="e", pady=(10, 0))
        self.bind("<KeyPress>", self._key)
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.grab_set()
        self.focus_force()
        parent.app.sw.suspended = True

    def _finish(self, value):
        self.master.app.sw.suspended = False
        self.grab_release()
        self.destroy()
        self.on_done(value)

    def _cancel(self):
        self._finish(None) if self.combo else self._finish_cancel()

    def _finish_cancel(self):
        self.master.app.sw.suspended = False
        self.grab_release()
        self.destroy()

    def _key(self, e):
        ks = e.keysym
        if ks.startswith(("Shift", "Control", "Alt", "Win", "Super", "Meta")):
            return "break"
        if not self.combo:
            if ks == "Escape":
                self._finish_cancel()
            elif ks in api.VK_NAMES and ks not in ("Escape", "Return", "BackSpace", "space", "Tab"):
                self._finish(ks)
            else:
                self.err.config(text="Эта клавиша нужна для набора — выбери другую.")
            return "break"
        parts = []
        if api.is_down(api.VK_CONTROL):
            parts.append("<Control>")
        if api.is_down(api.VK_MENU):
            parts.append("<Alt>")
        if api.is_down(api.VK_SHIFT):
            parts.append("<Shift>")
        if api.is_down(api.VK_LWIN) or api.is_down(api.VK_RWIN):
            parts.append("<Super>")
        if not any(p in parts for p in ("<Control>", "<Alt>", "<Super>")):
            if ks == "Escape":
                self._finish(None)
                return "break"
            self.err.config(text="Нужна клавиша Ctrl, Alt или Win.")
            return "break"
        vk = e.keycode
        if 0x41 <= vk <= 0x5A or 0x30 <= vk <= 0x39:
            key = chr(vk).lower()
        elif vk in api.NAME_OF_VK:
            key = api.NAME_OF_VK[vk]
        else:
            self.err.config(text="Выбери букву, цифру или F1–F12.")
            return "break"
        self._finish("".join(parts) + key)
        return "break"


# --- запуск ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(prog="qwertsuken")
    ap.add_argument("--settings", action="store_true", help="открыть окно настроек")
    ap.add_argument("--clipboard", action="store_true", help="открыть историю буфера обмена")
    ap.add_argument("--debug", action="store_true", help="печатать решения в консоль")
    ap.add_argument("--version", action="version", version=f"qwertsuken {__version__}")
    args = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")     # консоль Windows может не знать кириллицу

    if not api.single_instance():
        if ask_running_instance(b"clipboard" if args.clipboard else b"settings"):
            return
        sys.exit(1)
    if args.clipboard:
        return

    first_run = not os.path.exists(store.CONFIG_FILE)
    if first_run or store.autostart_enabled():
        try:
            store.set_autostart(True)
        except OSError as e:
            print("qwertsuken: автозапуск не включён:", e)

    if not args.debug or sys.stdout is None:
        os.makedirs(os.path.dirname(store.LOG_FILE), exist_ok=True)
        log = open(store.LOG_FILE, "a", buffering=1, encoding="utf-8")
        sys.stdout = sys.stderr = log

    sw = WinSwitcher(debug=args.debug)
    if sw.km.group_for("ru") is None and sw.km.group_for("uk") is None:
        print("qwertsuken: в Windows нет русской или украинской раскладки", flush=True)
    sw.start()
    app = App(sw)
    sw.clip = app
    try:
        listen_commands({b"settings": lambda: app.call(app.show_settings),
                         b"clipboard": lambda: app.call(app.show_popup)})
    except OSError as e:
        print("qwertsuken: сокет команд недоступен:", e, flush=True)
    app.run(show_settings=args.settings or first_run)
    sw.stop()
