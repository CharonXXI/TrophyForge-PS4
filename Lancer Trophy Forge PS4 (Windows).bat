@echo off
rem Lanceur de Trophy Forge PS4 pour Windows (depuis les sources).
rem Premier lancement : crée un environnement Python et installe Qt (1 à 3 minutes).
setlocal
cd /d "%~dp0"
set "VENV=%APPDATA%\TrophyForge\venv"

if exist "%VENV%\Scripts\python.exe" goto check

where py >nul 2>nul
if %errorlevel%==0 (set "PY=py -3") else (set "PY=python")
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>nul
if errorlevel 1 (
  echo Python 3.9 ou plus recent est introuvable.
  echo Installe-le depuis https://www.python.org/downloads/ en cochant "Add python.exe to PATH", puis relance.
  pause
  exit /b 1
)
echo Premiere installation de Trophy Forge PS4, 1 a 3 minutes...
%PY% -m venv "%VENV%" || goto fail

:check
"%VENV%\Scripts\python.exe" -c "import PySide6.QtWebView, cryptography" >nul 2>nul
if errorlevel 1 (
  echo Installation des composants...
  "%VENV%\Scripts\python.exe" -m pip install -q --upgrade pip || goto fail
  "%VENV%\Scripts\python.exe" -m pip install -q -r requirements.txt || goto fail
)

start "" "%VENV%\Scripts\pythonw.exe" -m ps4trophy %*
exit /b 0

:fail
echo L'installation a echoue. Verifie ta connexion Internet et relance.
pause
exit /b 1
