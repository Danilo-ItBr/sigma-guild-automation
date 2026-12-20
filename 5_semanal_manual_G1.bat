@echo off
title Executar Fechamento Semanal - Manual G1 (Red Moon I)
cd /d "%~dp0"
echo ============================================================
echo   EXECUTANDO FECHAMENTO SEMANAL DA GUILDA - GUILDA 1
echo   Conta: LordCrypto (Red Moon I)
echo   Fechamento Semanal Oficial de Doacoes
echo ============================================================
echo.
set "SIGMA_CONTA=lordcrypto"
".venv\Scripts\python.exe" fechamento_manual.py
set "SIGMA_CONTA="
echo.
echo ============================================================
echo Fechamento concluido! Pressione qualquer tecla para fechar.
echo ============================================================
pause
