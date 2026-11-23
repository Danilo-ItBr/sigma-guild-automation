@echo off
title Executar Fechamento Semanal Oficial - Manual
cd /d "%~dp0"
echo ============================================================
echo   EXECUTANDO FECHAMENTO SEMANAL DA GUILDA (OFICIAL)
echo   Coleta Recente + Consolidacao Fechada + WhatsApp
echo ============================================================
echo.
".venv\Scripts\python.exe" fechamento_manual.py
echo.
echo ============================================================
echo Fechamento concluido! Pressione qualquer tecla para fechar.
echo ============================================================
pause
