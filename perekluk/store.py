"""Хранение настроек, исключений, выученных слов и автозапуска."""
import json
import os
import sys

CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "perekluk")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
EXCEPTIONS_FILE = os.path.join(CONFIG_DIR, "exceptions.txt")
LEARNED_FILE = os.path.join(CONFIG_DIR, "learned.tsv")
AUTOSTART_FILE = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")),
                              "autostart", "perekluk.desktop")
LOG_FILE = os.path.join(os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")), "perekluk.log")
PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DEFAULT_CONFIG = {
    "enabled": True,
    "languages": ["en", "ru", "uk"],  # какие языки участвуют в автопереключении
    "hotkey": "Pause",                # исправить/отменить последнее слово
    "double_shift": True,             # то же по двойному нажатию Shift
    "selection_hotkey": True,         # Shift + hotkey: перевести выделенный текст
    "sound": False,                   # щелчок при автоисправлении
    "excluded_apps": [],              # WM_CLASS окон, где ничего не трогаем
    "key_delay_ms": 1,                # пауза между вводимыми нажатиями
}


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
        print("perekluk: config.json не прочитан, беру настройки по умолчанию:", e)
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


def autostart_enabled():
    return os.path.exists(AUTOSTART_FILE)


def set_autostart(on):
    if not on:
        if os.path.exists(AUTOSTART_FILE):
            os.remove(AUTOSTART_FILE)
        return
    _atomic_write(AUTOSTART_FILE, f"""[Desktop Entry]
Type=Application
Name=Perekluk
Comment=Автопереключатель раскладки
Exec=sh -c 'cd "{PROJECT_DIR}" && exec {sys.executable} -m perekluk'
Icon=input-keyboard
X-GNOME-Autostart-enabled=true
""")
