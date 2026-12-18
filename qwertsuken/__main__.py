"""qwertsuken — автопереключатель раскладки EN ↔ RU/UA и история буфера обмена.

    python3 -m qwertsuken            # с иконкой в трее
    python3 -m qwertsuken --no-tray  # без иконки (Linux)
    python3 -m qwertsuken --debug    # печатать решения в терминал (без записи на диск)
"""
import sys


def main():
    if sys.platform == "win32":
        from .win.app import main as platform_main
    else:
        from .app_linux import main as platform_main
    return platform_main()


if __name__ == "__main__":
    main()
