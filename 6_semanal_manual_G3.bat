@echo off
title Executar Fechamento Semanal - Manual G3 (Red Moon III)
cd /d "%~dp0"
echo ============================================================
echo   EXECUTANDO FECHAMENTO SEMANAL DA GUILDA - GUILDA 2
echo   Conta: LordSkull (Red Moon III)
echo   Fechamento Semanal Oficial de Doacoes
echo ============================================================
echo.
set "SIGMA_CONTA=lordskull"
".venv\Scripts\python.exe" fechamento_manual.py
set "SIGMA_CONTA="
echo.
echo ============================================================
echo Fechamento concluido! Pressione qualquer tecla para fechar.
echo ============================================================
pause
