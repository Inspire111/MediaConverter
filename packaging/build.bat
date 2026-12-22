@echo off
rem Builds dist\MediaConverter.exe on your own computer.
cd /d "%~dp0\.."
python -m pip install -r requirements-dev.txt || exit /b 1
python -m PyInstaller --noconfirm --clean packaging\MediaConverter.spec || exit /b 1
echo Built dist\MediaConverter.exe
