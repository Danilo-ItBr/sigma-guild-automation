@echo off
title Executar Robo Sigma - Manual G3 (Red Moon III)
cd /d "%~dp0"
echo ============================================================
echo   EXECUTANDO ROBO SIGMA MANUALMENTE - GUILDA 2
echo   Conta: LordSkull (Red Moon III)
echo   Relatorio Semanal de Doacoes
echo ============================================================
echo.
set "SIGMA_CONTA=lordskull"
".venv\Scripts\python.exe" main.py
set "SIGMA_CONTA="
echo.
echo ============================================================
echo Processo concluido! Pressione qualquer tecla para fechar.
echo ============================================================
pause
