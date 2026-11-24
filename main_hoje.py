"""
main_hoje.py — Coleta até a data atual (Hoje) + Membros + Consolidação + WhatsApp
==================================================================================
Utilizado pelo Executar_Robo_Hoje.bat para coletar doações do dia de hoje (em tempo real),
além de D-1 (se ainda não coletado), consolidar a semana e enviar o relatório atualizado.
"""

import asyncio
import io
import sys
from datetime import datetime, timedelta

# Garante que emojis e caracteres especiais sejam gravados sem erro no log do Windows (cmd/batch)
if sys.stdout and hasattr(sys.stdout, 'buffer'):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
if sys.stderr and hasattr(sys.stderr, 'buffer'):
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')
import gspread
from playwright.async_api import async_playwright

import config
from members_scraper import scrape_and_save_members
from consolidator import consolidate_weekly
from message_builder import build_weekly_message
from whatsapp_sender import send_whatsapp_message

from scraper import (
    find_player_page,
    close_guild_modal,
    collect_and_sync_donations,
)

TARGET_SHEET_NAME = config.SHEET_DOACOES


def _banner(titulo: str):
    sep = "=" * 60
    print(f"\n{sep}")
    print(f"  {titulo}")
    print(f"{sep}")


async def main():
    agora = datetime.now()
    ontem = agora - timedelta(days=1)

    hoje_game = agora.strftime("%d/%m")
    hoje_full = agora.strftime("%d/%m/%Y")

    ontem_game = ontem.strftime("%d/%m")
    ontem_full = ontem.strftime("%d/%m/%Y")

    _banner(f"Robô Sigma Guilda (COLETA ATÉ HOJE) — {agora.strftime('%d/%m/%Y %H:%M:%S')}")
    print(f"Coleta do log completo da guilda (D-1: {ontem_full} | HOJE: {hoje_full})")
    coleta_ok = False

    # ── Passo 1: Conecta ao Chrome via CDP ───────────────────────────────────
    _banner("Passo 1/7 — Conectando ao Chrome")
    async with async_playwright() as p:
        try:
            browser = await p.chromium.connect_over_cdp(config.CDP_URL)
            print(f"✅ Conectado ao Chrome em {config.CDP_URL}")
        except Exception as e:
            print(f"❌ Falha ao conectar ao Chrome: {e}")
            print("   Certifique-se de que o jogo está aberto com o Abrir_Sigma_Robo.bat.")
            return

        page = await find_player_page(browser)
        if not page:
            print("❌ Janela do Sigma Project não encontrada.")
            return
        print(f"✅ Página encontrada: '{await page.title()}'")

        try:
            # ── Passo 2: scrapa MEMBROS ───────────────────────────────────────
            _banner("Passo 2/7 — Coletando lista de membros atual")
            try:
                members = await scrape_and_save_members(page)
                if members:
                    print(f"✅ {len(members)} membros atualizados em '{config.SHEET_MEMBROS}'.")
                else:
                    print(f"⚠️ Lista de membros não foi lida; '{config.SHEET_MEMBROS}' foi mantida como estava.")
            except Exception as e:
                print(f"⚠️ Falha ao coletar membros: {e}")
                print(f"   '{config.SHEET_MEMBROS}' mantida como estava; seguindo para as doações.")

            # ── Passo 3: scrapa REGISTRO (todas as datas visíveis) ────────────
            _banner("Passo 3/7 — Coletando doações do Tesouro")
            resumo = await collect_and_sync_donations(page)
            coleta_ok = True
            print(f"✅ Coleta concluída: {resumo['doacoes']} doações em {resumo['datas']} datas.")

            # ── Passo 4: fecha painel da guilda ───────────────────────────────
            _banner("Passo 4/7 — Fechando painel da Guilda")
            await close_guild_modal(page)
            print("✅ Painel fechado.")

        except Exception as e:
            print(f"❌ Erro durante coleta dos dados: {e}")
            import traceback
            traceback.print_exc()
            print("⚠️  A planilha NÃO foi alterada. O relatório sairá com aviso de dados parciais.")

    if not coleta_ok:
        print("❌ COLETA INCOMPLETA: os números podem estar defasados em relação ao jogo.")

    # ── Passo 5: consolida semana ─────────────────────────────────────────────
    _banner("Passo 5/7 — Consolidando doações da semana (incluindo HOJE)")
    try:
        consolidation = consolidate_weekly()
        if not consolidation["membros"]:
            print("Nenhum membro na planilha desta conta; coleta provavelmente falhou. "
                  "Mensagem não enviada.")
            return
        semana = consolidation["semana"]
        n_ok   = sum(1 for d in consolidation["membros"].values() if d["status"] == "ok")
        n_tot  = len(consolidation["membros"])
        print(f"✅ Consolidação concluída: {n_ok}/{n_tot} membros na meta.")
        print(f"   Período: {semana['inicio'].strftime('%d/%m/%Y')} a {semana['fim'].strftime('%d/%m/%Y')}")
    except Exception as e:
        print(f"❌ Erro na consolidação: {e}")
        import traceback
        traceback.print_exc()
        return

    # ── Passo 6: monta mensagem ───────────────────────────────────────────────
    _banner("Passo 6/7 — Montando mensagem WhatsApp")
    try:
        aviso = None
        if not coleta_ok:
            aviso = ("A coleta de hoje falhou no jogo; os números abaixo podem estar "
                     "desatualizados. A planilha não foi alterada.")
        mensagem = build_weekly_message(consolidation, aviso=aviso)
        print("✅ Mensagem montada:")
        print("-" * 40)
        print(mensagem)
        print("-" * 40)
    except Exception as e:
        print(f"❌ Erro ao montar mensagem: {e}")
        import traceback
        traceback.print_exc()
        return

    # ── Passo 7: envia WhatsApp ───────────────────────────────────────────────
    _banner("Passo 7/7 — Enviando mensagem no WhatsApp")
    try:
        sucesso = await send_whatsapp_message(config.WHATSAPP_GROUP_NAME, mensagem)
        if sucesso:
            print(f"✅ Mensagem enviada para '{config.WHATSAPP_GROUP_NAME}'!")
        else:
            print(f"❌ Falha ao enviar mensagem. Verifique os logs acima.")
    except Exception as e:
        print(f"❌ Erro ao enviar WhatsApp: {e}")
        import traceback
        traceback.print_exc()

    _banner(f"Robô finalizado — {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}")


if __name__ == "__main__":
    asyncio.run(main())
