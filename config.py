"""
config.py - Carrega o perfil da conta ativa do robô.

A conta é escolhida pela variável de ambiente SIGMA_CONTA (padrão: lordcrypto).
Cada perfil fica em perfis/<conta>.json e define guilda, grupo do WhatsApp,
planilha, abas e a porta do Chrome daquela conta.

Assim o mesmo código roda nas duas contas sem duplicar o projeto.
"""

import json
import os
from datetime import datetime as _datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PERFIS_DIR = os.path.join(BASE_DIR, "perfis")
CREDENTIALS_FILE = os.path.join(BASE_DIR, "credentials.json")
GAME_URL = "https://poke.sigmaproject.online/play"

CONTA = (os.environ.get("SIGMA_CONTA") or "lordcrypto").strip().lower()


def carregar_perfil(conta):
    caminho = os.path.join(PERFIS_DIR, f"{conta}.json")
    if not os.path.exists(caminho):
        disponiveis = sorted(
            f[:-5] for f in os.listdir(PERFIS_DIR) if f.endswith(".json")
        ) if os.path.isdir(PERFIS_DIR) else []
        raise FileNotFoundError(
            f"Perfil '{conta}' não encontrado em {caminho}. "
            f"Contas disponíveis: {', '.join(disponiveis) or 'nenhuma'}."
        )
    with open(caminho, "r", encoding="utf-8") as f:
        return json.load(f)


_perfil = carregar_perfil(CONTA)

# Identificação
CONTA_NOME = _perfil.get("conta", CONTA)
GUILD_NAME = _perfil["guilda"]
GUILD_TAG = _perfil.get("guilda_tag", "")

# Jogo
CDP_PORT = int(_perfil.get("porta_cdp", 9222))
CDP_URL = f"http://localhost:{CDP_PORT}"
CHROME_PROFILE_DIR = os.path.join(BASE_DIR, _perfil.get("perfil_chrome", "chrome_profile"))
TARGET_PLAYER = _perfil.get("jogador", "")

# Planilha
SPREADSHEET_ID = _perfil["planilha_id"]
_sufixo = _perfil.get("sufixo_abas", "")
SHEET_DOACOES = f"g_doacoes{_sufixo}"
SHEET_MEMBROS = f"g_membros{_sufixo}"

# Regras e destino
META_SEMANAL = int(_perfil.get("meta_semanal", 4000000))
WHATSAPP_GROUP_NAME = _perfil["grupo_whatsapp"]

# Piso opcional: doações anteriores a esta data são ignoradas na coleta
# (usado para não trazer de volta o histórico de outra guilda que ainda
# aparece no log do jogo). Formato no JSON: "DD/MM/AAAA".
_data_minima = _perfil.get("data_minima")
DATA_MINIMA = _datetime.strptime(_data_minima, "%d/%m/%Y").date() if _data_minima else None
