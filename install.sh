#!/bin/bash
# Добавляет perekluk в автозапуск текущего пользователя.
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
mkdir -p ~/.config/autostart
cat > ~/.config/autostart/perekluk.desktop <<DESK
[Desktop Entry]
Type=Application
Name=Perekluk
Comment=Автопереключатель раскладки
Exec=sh -c 'cd "$DIR" && exec python3 -m perekluk'
Icon=input-keyboard
X-GNOME-Autostart-enabled=true
DESK
echo "Автозапуск: ~/.config/autostart/perekluk.desktop"
[ -f /usr/share/hunspell/uk_UA.dic ] || echo "Для украинского: sudo apt install hunspell-uk"
