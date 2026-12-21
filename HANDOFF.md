# HANDOFF: qwertsuken — 0.7.0 (опечатки, повторяемая отмена), дальше macOS
Обновлено: 2026-12-20 · Ветка: main @ bf6f222 · Незакоммичено: только HANDOFF.md (не коммитить)

## Цель
Аналог Punto Switcher (EN↔RU/UA + история буфера) для Linux X11, Windows, потом macOS. Репо публичный: github.com/tochilka2-cmd/qwertsuken.

## Сделано
- Linux 0.4–0.5: история буфера (Super+V, сохраняется на диск), IBusGuard, фиксы первой буквы. У пользователя стоит 0.4.2 (0.5.0 не подтверждён).
- 0.6.0 (2026-12-18): Windows-версия — qwertsuken/win/{api,keymap,engine,app}.py; ядро общее (keymap_base.py, detector, dicts через spylls).
  Релиз: Qwertsuken-0.6.0-setup.exe (Inno Setup, per-user), portable zip, .deb.
- Выбор сочетаний в настройках (Клавиши → клавиша исправления; Буфер обмена → сочетание истории). Windows по умолчанию Ctrl+Alt+V + запасные (Win+Shift+V занят системой).
- CI windows-latest: тесты детектора/раскладок + ЖИВОЙ тест SendInput в Tk (проходит: «ghbdtn rfr ltkf» → «привет как дела»).

- 0.7.0 (2026-12-20): detector.fix_typo (+ после смены раскладки), отмена Pause сколько угодно раз (и retro-слова),
  ручной перевод до пробела не откатывается (State.buf_manual), Linux: Pause во время fix → pending_manual,
  настройки spellcheck и log_words. Живые тесты: Linux — scratchpad lt/run.sh (8 сценариев), Windows — CI test_windows.py.

## Осталось
- [ ] Пользователь: поставить 0.7.0 (dist/qwertsuken_0.7.0_all.deb; у него стоит 0.5.0) и Windows-сборку; пример «нестабильного срабатывания» — включить «Записывать решения в журнал».
- [ ] Пользователь проверяет 0.6.0 на домашнем ПК (TOCHILKA2): SmartScreen, трей, исправление, Ctrl+Alt+V, окно настроек.
- [ ] macOS (нет Mac для проверки, без подписи): CGEventTap + Accessibility, TIS для раскладок.
- [ ] Не проверено на живой Windows: Tk-окно истории (фокус/SetForegroundWindow), pystray меню, convert_selection, окна «от администратора».

## Решения
- Windows: исправление — Unicode-ввод (KEYEVENTF_UNICODE), нажатия во время исправления проглатываются в pending и отдаются с меткой REPLAY; свои события — dwExtraInfo OURS.
- Раскладка: PostMessage WM_INPUTLANGCHANGEREQUEST; после переключения группа «форсится» до 1 с.
- __main__.py — диспетчер: win32 → win.app.main, иначе app_linux.main.

## Подводные камни
- Консоль Windows в CI cp1252 → PYTHONUTF8=1 в workflow; в app stdout.reconfigure(errors="replace").
- Права 0o600 в Windows не проверяются (тест условный).
- git add -A в этом репо нельзя (HANDOFF.md попадёт в публичный репо) — добавлять файлы явно.

## Проверка состояния
```bash
cd ~/Projects/qwertsuken && git log --oneline -3 && gh release view v0.6.0 --json assets -q '.assets[].name'
python3 tests/test_detector.py | tail -1
```

## Следующий шаг
Дождаться отзыва пользователя о Windows-версии; по журналу %LOCALAPPDATA%\Qwertsuken\qwertsuken.log чинить. Потом macOS.
