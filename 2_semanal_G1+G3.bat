@echo off
rem ============================================================
rem 2_runfechamento.bat — Roda tudo automaticamente (G1 + G3)
rem Fechamento Semanal Oficial de Doacoes (Ciclo Encerrado)
rem ============================================================
title Robo Sigma - Fechamento Semanal (G1 + G3)
cd /d "%~dp0"

echo ======= %DATE% %TIME% - FECHAMENTO LordCrypto (Red Moon I) ======= >> scraper.log
set "SIGMA_CONTA=lordcrypto"
".venv\Scripts\python.exe" fechamento_manual.py >> scraper.log 2>&1
set "SIGMA_CONTA="

timeout /t 60 /nobreak >nul

echo ======= %DATE% %TIME% - FECHAMENTO LordSkull (Red Moon III) ======= >> scraper.log
set "SIGMA_CONTA=lordskull"
".venv\Scripts\python.exe" fechamento_manual.py >> scraper.log 2>&1
set "SIGMA_CONTA="
