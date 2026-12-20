# Сборка Qwertsuken для Windows: папка с программой (PyInstaller), zip и установщик (Inno Setup).
# Запуск из корня проекта:  powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
$ErrorActionPreference = "Stop"
$ver = (Select-String -Path qwertsuken\__init__.py -Pattern '__version__ = "(.+?)"').Matches[0].Groups[1].Value
Write-Host "Qwertsuken $ver"
python -m pip install --upgrade pip
python -m pip install -r packaging\windows\requirements.txt
python packaging\fetch_dicts.py dicts
python -m PyInstaller --noconfirm --clean --windowed --name Qwertsuken `
  --icon packaging\windows\qwertsuken.ico `
  --add-data "qwertsuken\icons;qwertsuken\icons" `
  --add-data "qwertsuken\freq;qwertsuken\freq" `
  --add-data "dicts;dicts" `
  --hidden-import pystray._win32 `
  --collect-submodules spylls `
  packaging\windows\qwertsuken_win.py
if (!(Test-Path dist\Qwertsuken\Qwertsuken.exe)) { throw "сборка не получилась" }
Copy-Item LICENSE dist\Qwertsuken\LICENSE.txt
Compress-Archive -Path dist\Qwertsuken\* -DestinationPath "dist\Qwertsuken-$ver-windows-portable.zip" -Force
$iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
if (!(Test-Path $iscc)) { choco install innosetup -y --no-progress; }
& $iscc "/DAppVersion=$ver" packaging\windows\qwertsuken.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup: ошибка $LASTEXITCODE" }
Get-ChildItem dist\*.zip, dist\*.exe
