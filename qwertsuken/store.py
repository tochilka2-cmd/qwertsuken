"""Хранение настроек, исключений, выученных слов и автозапуска."""
import json
import os
import sys

WINDOWS = sys.platform == "win32"
MACOS = sys.platform == "darwin"

if WINDOWS:
    _APPDATA = os.environ.get("APPDATA") or os.path.expanduser("~\\AppData\\Roaming")
    _LOCAL = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local")
    CONFIG_DIR = os.path.join(_APPDATA, "Qwertsuken")
else:
    CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "qwertsuken")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
EXCEPTIONS_FILE = os.path.join(CONFIG_DIR, "exceptions.txt")
LEARNED_FILE = os.path.join(CONFIG_DIR, "learned.tsv")
DATA_DIR = CONFIG_DIR if WINDOWS else \
    os.path.join(os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share")), "qwertsuken")
CLIP_FILE = os.path.join(DATA_DIR, "clipboard.json")   # история буфера (если сохранять)
AUTOSTART_FILE = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")),
                              "autostart", "qwertsuken.desktop")
LOG_FILE = os.path.join(_LOCAL, "Qwertsuken", "qwertsuken.log") if WINDOWS else \
    os.path.join(os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")), "qwertsuken.log")
PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSTALLED = PROJECT_DIR == "/usr/lib/qwertsuken"   # установлен из .deb
SOCKET_FILE = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or os.path.dirname(LOG_FILE),
                           "qwertsuken.sock")
ICON_PNG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons", "qwertsuken.png")
ICON_OFF_PNG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons", "qwertsuken-off.png")
ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons", "qwertsuken.svg")
def layout_icon(layout, enabled=True, ext="svg"):
    """Значок с раскладкой (us, ru, ua…); для незнакомой раскладки — обычный значок."""
    code = {"us": "en", "gb": "en", "ru": "ru", "ua": "ua"}.get(layout)
    if code is None:
        return {"svg": (ICON_OFF, ICON), "png": (ICON_OFF_PNG, ICON_PNG)}[ext][bool(enabled)]
    return os.path.join(os.path.dirname(ICON_PNG), f"layout-{code}{'' if enabled else '-off'}.{ext}")


LAYOUT_NAMES = {"us": "английская", "gb": "английская", "ru": "русская", "ua": "украинская"}
ICON_OFF = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons", "qwertsuken-off.svg")

DEFAULT_CONFIG = {
    "enabled": True,
    "languages": ["en", "ru", "uk"],  # какие языки участвуют в автопереключении
    "hotkey": "Pause",                # исправить/отменить последнее слово
    "double_shift": True,             # то же по двойному нажатию Shift
    "selection_hotkey": True,         # Shift + hotkey: перевести выделенный текст
    "sound": False,                   # щелчок при автоисправлении
    "clip_history": True,             # история буфера обмена
    "clip_selections": True,          # выделенный текст тоже попадает в историю
    "clip_hotkey": "<Super>v",        # окно истории
    "clip_size": 50,                  # сколько записей помнить
    "clip_persist": True,             # сохранять историю на диск (переживает перезагрузку)
    "excluded_apps": [],              # WM_CLASS окон, где ничего не трогаем
    "key_delay_ms": 1,                # пауза между вводимыми нажатиями
    "stop_ibus": True,                # останавливать IBus (Cinnamon запускает его сам)
    "spellcheck": True,               # исправлять опечатки (првиет → привет)
    "log_words": False,               # писать решения (со словами) в журнал — для отладки
}
if WINDOWS:
    # Win+V в Windows — её собственная история буфера
    DEFAULT_CONFIG["clip_hotkey"] = "<Control><Alt>v"   # Win+V и Win+Shift+V заняты Windows
    DEFAULT_CONFIG["clip_selections"] = False   # в Windows нет «выделения» как буфера


def _atomic_write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_FILE, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except FileNotFoundError:
        save_config(cfg)
    except (OSError, ValueError) as e:
        print("qwertsuken: config.json не прочитан, беру настройки по умолчанию:", e)
    return cfg


def save_config(cfg):
    _atomic_write(CONFIG_FILE, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")


def load_exceptions():
    try:
        with open(EXCEPTIONS_FILE, encoding="utf-8") as f:
            return {l.strip().lower() for l in f if l.strip()}
    except FileNotFoundError:
        return set()


def save_exceptions(words):
    _atomic_write(EXCEPTIONS_FILE, "".join(w + "\n" for w in sorted(words)))


def load_learned():
    out = {}
    try:
        with open(LEARNED_FILE, encoding="utf-8") as f:
            for line in f:
                parts = line.rstrip("\n").split("\t")
                if len(parts) == 2 and parts[0]:
                    out[parts[0]] = parts[1] or None
    except FileNotFoundError:
        pass
    return {k: v for k, v in out.items() if v}   # пустой язык = слово «разучено»


def save_learned(learned):
    _atomic_write(LEARNED_FILE, "".join(f"{w}\t{l}\n" for w, l in sorted(learned.items())))


_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _win_exe():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return f'"{pyw if os.path.exists(pyw) else sys.executable}" -m qwertsuken'


def autostart_enabled():
    if WINDOWS:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
                winreg.QueryValueEx(k, "Qwertsuken")
            return True
        except OSError:
            return False
    return os.path.exists(AUTOSTART_FILE)


def command_line(*args):
    """Команда запуска программы (установленной или из папки проекта)."""
    extra = "".join(" " + a for a in args)
    if INSTALLED:
        return "qwertsuken" + extra
    return f"sh -c 'cd \"{PROJECT_DIR}\" && exec {sys.executable} -m qwertsuken{extra}'"


def set_autostart(on):
    if WINDOWS:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, "Qwertsuken", 0, winreg.REG_SZ, _win_exe())
            else:
                try:
                    winreg.DeleteValue(k, "Qwertsuken")
                except OSError:
                    pass
        return
    if not on:
        if os.path.exists(AUTOSTART_FILE):
            os.remove(AUTOSTART_FILE)
        return
    exec_line, icon = command_line(), ("qwertsuken" if INSTALLED else ICON)
    _atomic_write(AUTOSTART_FILE, f"""[Desktop Entry]
Type=Application
Name=Qwertsuken
Comment=Автопереключатель раскладки
Exec={exec_line}
Icon={icon}
X-GNOME-Autostart-enabled=true
""")


def migrate_from_perekluk():
    """Программа раньше называлась perekluk: переносим настройки и автозапуск."""
    if WINDOWS:
        return
    base = os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config"))
    old_dir = os.path.join(base, "perekluk")
    if os.path.isdir(old_dir) and not os.path.exists(CONFIG_DIR):
        os.rename(old_dir, CONFIG_DIR)
    old_auto = os.path.join(base, "autostart", "perekluk.desktop")
    if os.path.exists(old_auto):
        os.remove(old_auto)
        set_autostart(True)
    cache = os.path.dirname(LOG_FILE)
    for name in ("perekluk.log", "perekluk.lock"):
        try:
            os.remove(os.path.join(cache, name))
        except OSError:
            pass
