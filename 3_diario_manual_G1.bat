@echo off
title Executar Robo Sigma - Manual G1 (Red Moon I)
cd /d "%~dp0"
echo ============================================================
echo   EXECUTANDO ROBO SIGMA MANUALMENTE - GUILDA 1
echo   Conta: LordCrypto (Red Moon I)
echo   Relatorio Semanal de Doacoes
echo ============================================================
echo.
set "SIGMA_CONTA=lordcrypto"
".venv\Scripts\python.exe" main.py
set "SIGMA_CONTA="
echo.
echo ============================================================
echo Processo concluido! Pressione qualquer tecla para fechar.
echo ============================================================
pause
