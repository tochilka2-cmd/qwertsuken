#!/bin/bash
# Добавляет Qwertsuken в автозапуск текущего пользователя.
set -e
cd "$(dirname "$0")"
python3 -c "from qwertsuken import store; store.set_autostart(True); print('Автозапуск:', store.AUTOSTART_FILE)"
[ -f /usr/share/hunspell/uk_UA.dic ] || echo "Для украинского: sudo apt install hunspell-uk"
