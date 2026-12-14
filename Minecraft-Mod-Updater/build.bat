@echo off
setlocal
py -m pip install --upgrade pyinstaller
py -m PyInstaller --noconfirm --clean --onefile --windowed --name MinecraftModUpdater src\updater.py
copy /Y settings.json dist\settings.json
echo.
echo Build concluido: dist\MinecraftModUpdater.exe
pause
