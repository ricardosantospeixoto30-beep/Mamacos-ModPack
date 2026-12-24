@echo off
cd /d "%~dp0"
if exist dist\MamacosInstaller.exe del dist\MamacosInstaller.exe
if exist dist\MamacosInstaller.exe goto :aberto
py -m pip install --upgrade pyinstaller pillow || goto :erro
set ICONE=
if exist icone.ico set ICONE=--icon icone.ico --add-data "icone.ico;."
py -m PyInstaller --noconfirm --clean --onefile --windowed --name MamacosInstaller %ICONE% interface.py || goto :erro
echo.
echo Feito: dist\MamacosInstaller.exe
pause
exit /b 0
:aberto
echo.
echo Fecha o MamacosInstaller.exe e corre o build outra vez.
pause
exit /b 1
:erro
echo.
echo O build falhou. Le as mensagens acima.
pause
exit /b 1
