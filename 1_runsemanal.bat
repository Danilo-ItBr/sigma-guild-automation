@echo off
rem ============================================================
rem 1_runsemanal.bat — Roda tudo automaticamente (G1 + G2)
rem Relatorio Semanal de Doacoes (Acompanhamento em andamento)
rem ============================================================
title Robo Sigma - Relatorio Semanal (G1 + G2)
cd /d "%~dp0"

echo ======= %DATE% %TIME% - LordCrypto (Red Moon I) ======= >> scraper.log
set "SIGMA_CONTA=lordcrypto"
".venv\Scripts\python.exe" main.py >> scraper.log 2>&1
set "SIGMA_CONTA="

timeout /t 60 /nobreak >nul

echo ======= %DATE% %TIME% - LordSkull (Red Moon II) ======= >> scraper.log
set "SIGMA_CONTA=lordskull"
".venv\Scripts\python.exe" main.py >> scraper.log 2>&1
set "SIGMA_CONTA="
