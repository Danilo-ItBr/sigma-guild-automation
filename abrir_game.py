"""
abrir_game.py - Abre o Chrome do jogo com o perfil e a porta da conta ativa.

Cada conta tem seu próprio perfil de Chrome (user-data-dir) e sua própria porta
de depuração, porque o jogo guarda a sessão no navegador: uma janela não segura
dois logins ao mesmo tempo.

Uso:  python abrir_game.py [conta]     (padrão: lordcrypto)
"""

import os
import subprocess
import sys

if len(sys.argv) > 1:
    os.environ["SIGMA_CONTA"] = sys.argv[1].strip().lower()

import config

CHROME_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]


def main():
    chrome = next((p for p in CHROME_PATHS if os.path.exists(p)), None)
    if not chrome:
        print("Chrome não encontrado. Ajuste CHROME_PATHS em abrir_game.py.")
        return 1

    os.makedirs(config.CHROME_PROFILE_DIR, exist_ok=True)
    args = [
        chrome,
        f"--user-data-dir={config.CHROME_PROFILE_DIR}",
        f"--remote-debugging-port={config.CDP_PORT}",
        "--remote-allow-origins=*",
        "--disable-background-timer-throttling",
        "--disable-backgrounding-occluded-windows",
        "--disable-renderer-backgrounding",
        f"--app={config.GAME_URL}",
    ]
    print(f"[{config.CONTA_NOME}] Abrindo Chrome: perfil {os.path.basename(config.CHROME_PROFILE_DIR)}, "
          f"porta {config.CDP_PORT}")
    subprocess.Popen(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
