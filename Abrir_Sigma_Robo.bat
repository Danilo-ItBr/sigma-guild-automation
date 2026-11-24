@echo off
cd /d "%~dp0"
set "CONTA=%~1"
if "%CONTA%"=="" set "CONTA=lordcrypto"
".venv\Scripts\python.exe" abrir_game.py "%CONTA%"
