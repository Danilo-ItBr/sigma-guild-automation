"""
fechamento_manual.py — Disparo Manual do Fechamento Semanal da Guilda
=====================================================================
Utilizado pelo Executar_Fechamento_Semanal.bat para forçar o fechamento
do ciclo semanal a qualquer momento (ex: domingo à noite ou segunda de madrugada),
coletando dados atualizados do jogo e disparando a mensagem oficial de fechamento.
"""

import asyncio
import io
import os
import subprocess
import sys
from datetime import datetime, timedelta

# Garante saída UTF-8 no Windows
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


def launch_game_if_closed():
    """Inicia o jogo via abrir_game.py caso o Chrome não esteja aberto."""
    base_dir = os.path.dirname(os.path.abspath(__file__))
    python_exe = os.path.join(base_dir, ".venv", "Scripts", "python.exe")
    script_path = os.path.join(base_dir, "abrir_game.py")
    print(f"🚀 O jogo estava fechado. Disparando inicialização automática para a conta '{config.CONTA}'...")
    try:
        subprocess.Popen(
            [python_exe, script_path, config.CONTA],
            cwd=base_dir,
            creationflags=subprocess.CREATE_NEW_CONSOLE
        )
        return True
    except Exception as e:
        print(f"❌ Erro ao disparar o abrir_game.py: {e}")
        return False


async def wake_up_game_from_sleep(page):
    print("⚡ Acordando o jogo e removendo modo descanso de tela...")
    try:
        await page.bring_to_front()
        await page.mouse.move(200, 200)
        await page.wait_for_timeout(300)
        await page.mouse.move(400, 400)
        await page.wait_for_timeout(300)
        await page.evaluate('''() => {
            window.dispatchEvent(new Event('mousemove'));
            window.dispatchEvent(new Event('keydown'));
            window.dispatchEvent(new Event('focus'));
            document.body.dispatchEvent(new Event('click'));
        }''')
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(1000)
        print("✅ Jogo acordado e tela ativa.")
    except Exception as e:
        print(f"⚠️ Aviso ao acordar jogo: {e}")


async def dismiss_initial_popups(page):
    print("🧹 Verificando e fechando propagandas/pop-ups...")
    await page.wait_for_timeout(3000)
    for _ in range(3):
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(600)

    await page.evaluate('''() => {
        const closeSelectors = [
            'button[class*="fechar"]',
            'div[class*="fechar"]',
            'button[aria-label*="close" i]',
            'button[aria-label*="fechar" i]',
            'button.close',
            'span.close',
            'button:has-text("Fechar")',
            'button:has-text("Entendi")',
            'button:has-text("OK")'
        ];
        for (const sel of closeSelectors) {
            try {
                const elements = document.querySelectorAll(sel);
                for (const el of elements) {
                    if (el.offsetParent !== null) {
                        el.click();
                    }
                }
            } catch (err) {}
        }
    }''')
    await page.wait_for_timeout(1000)
    await page.keyboard.press("Escape")
    print("✅ Tela do jogo limpa e pronta para o robô.")


async def main():
    agora = datetime.now()
    ontem = agora - timedelta(days=1)

    hoje_game = agora.strftime("%d/%m")
    hoje_full = agora.strftime("%d/%m/%Y")

    ontem_game = ontem.strftime("%d/%m")
    ontem_full = ontem.strftime("%d/%m/%Y")

    _banner(f"Robô Sigma Guilda (FECHAMENTO SEMANAL MANUAL) — {agora.strftime('%d/%m/%Y %H:%M:%S')}")
    print("🎯 Este processo forçará o relatório oficial de FECHAMENTO SEMANAL.")
    coleta_ok = False

    # ── Conexão e Scraping ───────────────────────────────────────────────────
    _banner("Passo 1/7 — Conectando ao Chrome do Jogo")
    async with async_playwright() as p:
        browser = None
        game_was_closed = False

        try:
            browser = await p.chromium.connect_over_cdp(config.CDP_URL, timeout=4000)
            print(f"✅ Jogo já estava aberto em {config.CDP_URL}")
        except Exception:
            print("⚠️ Jogo estava fechado. Disparando auto-start...")
            game_was_closed = True
            launch_game_if_closed()
            print("⏳ Aguardando 15 segundos para o jogo carregar completamente...")
            await asyncio.sleep(15)

            for tentativa in range(1, 5):
                try:
                    browser = await p.chromium.connect_over_cdp(config.CDP_URL, timeout=5000)
                    print(f"✅ Conectado ao jogo com sucesso na tentativa {tentativa}/4!")
                    break
                except Exception:
                    print(f"   Aguardando porta 9222... (tentativa {tentativa}/4)")
                    await asyncio.sleep(5)

        if not browser:
            print("❌ Falha crítica: Não foi possível conectar ao jogo.")
            return

        page = await find_player_page(browser)
        if not page:
            print("❌ Janela do Sigma Project não encontrada dentro do Chrome.")
            return
        print(f"✅ Janela do jogo identificada: '{await page.title()}'")

        if not game_was_closed:
            await wake_up_game_from_sleep(page)
            await dismiss_initial_popups(page)
        else:
            await dismiss_initial_popups(page)

        try:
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

            _banner("Passo 3/7 — Coletando doações do Tesouro")
            resumo = await collect_and_sync_donations(page)
            coleta_ok = True
            print(f"✅ Coleta concluída: {resumo['doacoes']} doações em {resumo['datas']} datas.")

            _banner("Passo 4/7 — Fechando painel da Guilda")
            await close_guild_modal(page)
            print("✅ Painel da guilda fechado (o jogo permanece aberto na tela).")

        except Exception as e:
            print(f"❌ Erro durante coleta dos dados: {e}")
            import traceback
            traceback.print_exc()
            print("⚠️  A planilha NÃO foi alterada. O fechamento sairá com aviso de dados parciais.")

    if not coleta_ok:
        print("❌ COLETA INCOMPLETA: os números podem estar defasados em relação ao jogo.")

    # ── Consolidação FORÇANDO FECHAMENTO ─────────────────────────────────────
    _banner("Passo 5/7 — Consolidando o FECHAMENTO SEMANAL")
    try:
        consolidation = consolidate_weekly(force_fechamento=True)
        if not consolidation["membros"]:
            print("Nenhum membro na planilha desta conta; coleta provavelmente falhou. "
                  "Mensagem não enviada.")
            return
        semana = consolidation["semana"]
        n_ok   = sum(1 for d in consolidation["membros"].values() if d["status"] == "ok")
        n_tot  = len(consolidation["membros"])
        print(f"✅ Consolidação ({consolidation['tipo_relatorio']}): {n_ok}/{n_tot} membros na meta.")
        print(f"   Ciclo Encerrado: {semana['inicio'].strftime('%d/%m/%Y')} a {semana['fim'].strftime('%d/%m/%Y')}")
    except Exception as e:
        print(f"❌ Erro na consolidação: {e}")
        import traceback
        traceback.print_exc()
        return

    # ── Monta mensagem de Fechamento ─────────────────────────────────────────
    _banner("Passo 6/7 — Montando mensagem de Fechamento Oficial")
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

    # ── Envia WhatsApp ───────────────────────────────────────────────────────
    _banner("Passo 7/7 — Enviando fechamento no WhatsApp")
    try:
        sucesso = await send_whatsapp_message(config.WHATSAPP_GROUP_NAME, mensagem)
        if sucesso:
            print(f"✅ Fechamento semanal enviado para '{config.WHATSAPP_GROUP_NAME}'!")
        else:
            print(f"❌ Falha ao enviar mensagem. Verifique os logs acima.")
    except Exception as e:
        print(f"❌ Erro ao enviar WhatsApp: {e}")
        import traceback
        traceback.print_exc()

    _banner(f"Fechamento finalizado com sucesso — {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}")


if __name__ == "__main__":
    asyncio.run(main())
