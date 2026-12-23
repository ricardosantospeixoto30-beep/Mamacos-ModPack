@echo off
cd /d "%~dp0"
py -m pip install --upgrade pyinstaller || goto :erro
py -m PyInstaller --noconfirm --clean --onefile --windowed --name MamacosInstaller --add-data "pack.json;." instalador.py || goto :erro
echo.
echo Feito: dist\MamacosInstaller.exe
pause
exit /b 0
:erro
echo.
echo O build falhou. Le as mensagens acima.
pause
exit /b 1
