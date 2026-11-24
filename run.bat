@echo off
rem Execucao agendada (Agendador de Tarefas): as duas contas, uma depois da outra.
rem O WhatsApp usa o mesmo perfil, entao os envios nao podem rodar ao mesmo tempo.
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
