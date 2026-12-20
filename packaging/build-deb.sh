#!/bin/bash
# Сборка .deb: packaging/build-deb.sh  →  dist/qwertsuken_<версия>_all.deb
set -euo pipefail
cd "$(dirname "$0")/.."
VER=$(python3 -c 'import re;print(re.search(r"__version__ = \"(.+?)\"", open("qwertsuken/__init__.py").read()).group(1))')
PKG=qwertsuken
ROOT=build/deb/${PKG}_${VER}_all
rm -rf "$ROOT"; mkdir -p "$ROOT/DEBIAN" dist

install -d "$ROOT/usr/lib/$PKG/$PKG/icons" "$ROOT/usr/bin" "$ROOT/usr/share/applications" \
           "$ROOT/usr/share/icons/hicolor/scalable/apps" "$ROOT/usr/share/doc/$PKG" "$ROOT/usr/share/man/man1"
install -m644 qwertsuken/*.py "$ROOT/usr/lib/$PKG/$PKG/"
install -m644 qwertsuken/icons/*.svg "$ROOT/usr/lib/$PKG/$PKG/icons/"
install -d "$ROOT/usr/lib/$PKG/$PKG/freq"
install -m644 qwertsuken/freq/*.txt.gz qwertsuken/freq/README.md "$ROOT/usr/lib/$PKG/$PKG/freq/"
install -m644 qwertsuken/icons/qwertsuken.svg "$ROOT/usr/share/icons/hicolor/scalable/apps/qwertsuken.svg"

cat > "$ROOT/usr/bin/$PKG" <<'SH'
#!/bin/sh
export PYTHONPATH="/usr/lib/qwertsuken${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m qwertsuken "$@"
SH
chmod 755 "$ROOT/usr/bin/$PKG"

cat > "$ROOT/usr/share/applications/$PKG.desktop" <<'DESK'
[Desktop Entry]
Type=Application
Name=Qwertsuken
GenericName=Keyboard layout switcher
GenericName[ru]=Переключатель раскладки
GenericName[uk]=Перемикач розкладки
Comment=Fixes words typed in the wrong keyboard layout
Comment[ru]=Исправляет слова, набранные не в той раскладке
Comment[uk]=Виправляє слова, набрані не в тій розкладці
Exec=qwertsuken --settings
Icon=qwertsuken
Terminal=false
Categories=Utility;
Keywords=keyboard;layout;switcher;punto;раскладка;клавиатура;розкладка;
DESK
chmod 644 "$ROOT/usr/share/applications/$PKG.desktop"

{ cat LICENSE; printf '\n\nqwertsuken/freq/*.txt.gz — частотные списки слов:\n'; cat qwertsuken/freq/README.md; } \
  > "$ROOT/usr/share/doc/$PKG/copyright"
chmod 644 "$ROOT/usr/share/doc/$PKG/copyright"
{ echo "$PKG ($VER) unstable; urgency=low"; echo; echo "  * Release $VER, see https://github.com/tochilka2-cmd/qwertsuken/releases"; echo
  echo " -- vik <tochilka2-cmd@users.noreply.github.com>  $(date -R)"; } | gzip -9n > "$ROOT/usr/share/doc/$PKG/changelog.gz"
gzip -9n < packaging/qwertsuken.1 > "$ROOT/usr/share/man/man1/$PKG.1.gz"
chmod 644 "$ROOT/usr/share/man/man1/$PKG.1.gz" "$ROOT/usr/share/doc/$PKG/changelog.gz"

SIZE=$(du -sk "$ROOT/usr" | cut -f1)
cat > "$ROOT/DEBIAN/control" <<CTRL
Package: $PKG
Version: $VER
Architecture: all
Section: utils
Priority: optional
Maintainer: vik <tochilka2-cmd@users.noreply.github.com>
Installed-Size: $SIZE
Depends: python3 (>= 3.10), python3-xlib, python3-gi, gir1.2-gtk-3.0, gir1.2-xapp-1.0, libx11-6, libxtst6, libxkbcommon0, libhunspell-1.7-0, hunspell-en-us, hunspell-ru
Recommends: hunspell-uk, pulseaudio-utils, gir1.2-keybinder-3.0
Homepage: https://github.com/tochilka2-cmd/qwertsuken
Description: automatic keyboard layout switcher for X11 (EN/RU/UA)
 Qwertsuken notices a word typed in the wrong keyboard layout
 (ghbdtn -> привет, руддщ -> hello), retypes it in the right one
 and switches the layout. Works on X11 desktops such as Cinnamon,
 MATE and XFCE, uses hunspell dictionaries, has a tray icon and
 a settings window.
CTRL
find "$ROOT" -type d -exec chmod 755 {} +
dpkg-deb --root-owner-group -Zxz --build "$ROOT" "dist/${PKG}_${VER}_all.deb" >/dev/null
echo "dist/${PKG}_${VER}_all.deb"
