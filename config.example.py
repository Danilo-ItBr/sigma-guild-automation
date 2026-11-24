"""
config.example.py - Exemplo de configuração do Robô Sigma Guilda.

O robô lê a conta ativa de `perfis/<conta>.json`, escolhida pela variável de
ambiente SIGMA_CONTA (padrão: lordcrypto). Copie `perfis/exemplo.example.json`
para `perfis/sua_conta.json` e preencha.

Campos do perfil:
  conta          - nome do jogador dono da conta
  guilda         - nome da guilda que aparece no rodapé do relatório
  guilda_tag     - tag da guilda no jogo (informativo)
  jogador        - usado para achar a aba certa do jogo
  grupo_whatsapp - grupo de destino do relatório
  planilha_id    - ID da planilha no Google Sheets
  sufixo_abas    - "" para as abas g_doacoes/g_membros, "_rm2" para as sufixadas
  porta_cdp      - porta de depuração do Chrome daquela conta (única por conta)
  perfil_chrome  - pasta do perfil do Chrome daquela conta (única por conta)
  meta_semanal   - meta de doação por membro
"""

CREDENTIALS_FILE = "credentials.json"
GAME_URL = "https://poke.sigmaproject.online/play"
