@echo off
rem Starts Media Converter from the source code. The first run installs what it needs.
cd /d "%~dp0"
where py >nul 2>nul && (set "PYTHON=py -3") || (set "PYTHON=python")
if not exist ".venv\installed" (
    echo Setting up Media Converter. This happens once and takes a minute or two.
    %PYTHON% -m venv .venv || goto :failed
    ".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt || goto :failed
    echo done> ".venv\installed"
)
start "" ".venv\Scripts\pythonw.exe" -m mediaconverter %*
exit /b 0

:failed
echo.
echo Setup did not finish. Check that Python 3.11 or newer is installed (python.org) and try again.
pause
exit /b 1
