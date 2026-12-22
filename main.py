"""
main.py — Orquestrador Principal do Robô Sigma Guilda
======================================================
Executado diariamente às 09:00 pelo Windows Task Scheduler via run.bat
(ou manualmente via Executar_Robo_Manual.bat a qualquer hora).

Fluxo Inteligente com Wake-up & Auto-Start:
  *** SE O JOGO ESTIVER ABERTO:
      1. Traz o jogo para primeiro plano e remove o modo descanso/hibernação de tela.
      2. Executa o scraping de Membros e Doações (Ontem + Hoje em tempo real).
      3. Publica o relatório formatado no WhatsApp.
      4. Mantém o jogo aberto normalmente.

  *** SE O JOGO ESTIVER FECHADO:
      5. Dispara automaticamente o comando para abrir o jogo (Abrir_Sigma_Robo.bat).
      6. Fecha propagandas e anúncios iniciais (Esc / botões de fechar).
      7. Executa o scraping de Membros e Doações (Ontem + Hoje em tempo real).
      8. Publica o relatório formatado no WhatsApp.
      9. Não fecha o jogo, mantém ele aberto na tela.
"""

import asyncio
import io
import os
import subprocess
import sys
from datetime import datetime, timedelta

# Garante saída UTF-8 no Windows para evitar erros de codificação em arquivos de log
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
    open_registro_list,
    collect_log_donations,
    group_donations_by_full_date,
    sync_donations_to_sheets,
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
    """
    Acorda o jogo caso ele esteja no modo descanso de tela / hibernação / ocioso.
    Traz a aba para o foco, simula movimento do mouse, clique suave e tecla de despertar.
    """
    print("⚡ [Passo 1] Acordando o jogo e removendo modo descanso de tela...")
    try:
        await page.bring_to_front()
        # Move o mouse pelo canvas do jogo para disparar listeners de atividade
        await page.mouse.move(200, 200)
        await page.wait_for_timeout(300)
        await page.mouse.move(400, 400)
        await page.wait_for_timeout(300)
        # Dispara eventos de atividade do usuário via JavaScript no DOM
        await page.evaluate('''() => {
            window.dispatchEvent(new Event('mousemove'));
            window.dispatchEvent(new Event('keydown'));
            window.dispatchEvent(new Event('focus'));
            document.body.dispatchEvent(new Event('click'));
        }''')
        # Pressiona Escape para fechar qualquer protetor/overlay de descanso
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(1000)
        print("✅ Jogo acordado e tela ativa.")
    except Exception as e:
        print(f"⚠️ Aviso ao acordar jogo: {e}")


async def dismiss_initial_popups(page):
    """
    Aguarda a tela de carregamento (main.carregando-tela) sumir e fecha
    modais/avisos/ofertas (div.anuncio-fundo, div.rw-fundo) antes da coleta.
    """
    print("🧹 Aguardando carregamento e fechando propagandas/pop-ups...")
    try:
        loading = page.locator("main.carregando-tela")
        if await loading.count() > 0:
            await loading.first.wait_for(state="hidden", timeout=30000)
    except Exception:
        pass

    await page.wait_for_timeout(1500)

    for _ in range(10):
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(400)

        # Clica diretamente nos botões de fechar dos anúncios/modais (sem pegar "DEPÓSITO X")
        close_btns = page.locator(
            'button.anuncio-fechar, div.anuncio-fundo button:has-text("Fechar"), '
            'div.rw-fundo button:has-text("Fechar"), div.rw-fundo button:has-text("×"), '
            'div.rw-fundo button[aria-label*="fechar" i], div.rw-fundo button[aria-label*="close" i], '
            '[role="dialog"][aria-modal="true"] button:has-text("Fechar"), '
            '[role="dialog"][aria-modal="true"] button:has-text("Entendi"), '
            '[role="dialog"][aria-modal="true"] button:has-text("OK")'
        )
        count = await close_btns.count()
        for idx in range(count):
            btn = close_btns.nth(idx)
            try:
                if await btn.is_visible():
                    await btn.click(timeout=1500)
                    await page.wait_for_timeout(300)
            except Exception:
                pass

        has_overlay = await page.evaluate('''() => {
            const overlays = document.querySelectorAll(
                'main.carregando-tela, div.anuncio-fundo, div.rw-fundo, [role="dialog"][aria-modal="true"]'
            );
            return Array.from(overlays).some(el => el.offsetParent !== null);
        }''')
        if not has_overlay:
            break
        await page.wait_for_timeout(600)

    print("✅ Tela do jogo limpa e pronta para o robô.")


async def collect_and_sync_donations(page):
    """
    Coleta o log completo da guilda (todas as datas visíveis, ~15 dias) e
    sincroniza na planilha sem apagar dados. Levanta erro se a tela não carregar.
    """
    await open_registro_list(page)
    records = await collect_log_donations(page)
    grouped = group_donations_by_full_date(records)
    if not grouped:
        raise RuntimeError("Log lido, mas nenhuma data válida foi encontrada.")
    return sync_donations_to_sheets(grouped)


async def main():
    agora = datetime.now()
    ontem = agora - timedelta(days=1)

    hoje_full = agora.strftime("%d/%m/%Y")
    ontem_full = ontem.strftime("%d/%m/%Y")

    _banner(f"Robô Sigma Guilda — {agora.strftime('%d/%m/%Y %H:%M:%S')}")
    print(f"Coleta do log completo da guilda (ontem: {ontem_full} | hoje: {hoje_full})")

    coleta_ok = False
    coleta_erro = None

    # ── Passo 1: Conecta ao Chrome via CDP (com Wake-up & Auto-Start) ────────
    _banner("Passo 1/7 — Conectando ao Chrome do Jogo")
    async with async_playwright() as p:
        browser = None
        game_was_closed = False

        # Primeira tentativa de conexão rápida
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

        # Garante tela 100% pronta e limpa nos dois cenários:
        if not game_was_closed:
            # Cenário 1 (Já aberto): Acorda da hibernação e limpa propagandas/pop-ups
            await wake_up_game_from_sleep(page)
            await dismiss_initial_popups(page)
        else:
            # Cenário 2 (Estava fechado): Limpa propagandas e anúncios de inicialização
            await dismiss_initial_popups(page)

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

            # ── Passo 4: fecha painel da guilda (jogo permanece aberto!) ─────
            _banner("Passo 4/7 — Fechando painel da Guilda")
            await close_guild_modal(page)
            print("✅ Painel da guilda fechado (o jogo permanece aberto na tela).")

        except Exception as e:
            coleta_erro = str(e)
            print(f"❌ Erro durante coleta dos dados: {e}")
            import traceback
            traceback.print_exc()
            print("⚠️  A planilha NÃO foi alterada. O relatório sairá com aviso de dados parciais.")

    if not coleta_ok:
        print("❌ COLETA INCOMPLETA: os números podem estar defasados em relação ao jogo.")

    # ── Passo 5: consolida semana ─────────────────────────────────────────────
    _banner("Passo 5/7 — Consolidando doações da semana")
    try:
        consolidation = consolidate_weekly()
        if not consolidation["membros"]:
            print("Nenhum membro na planilha desta conta; coleta provavelmente falhou. "
                  "Mensagem não enviada.")
            return
        semana = consolidation["semana"]
        n_ok   = sum(1 for d in consolidation["membros"].values() if d["status"] == "ok")
        n_tot  = len(consolidation["membros"])
        print(f"✅ Consolidação ({consolidation['tipo_relatorio']}): {n_ok}/{n_tot} membros na meta.")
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
        if os.environ.get("SIGMA_DRY_RUN") == "1":
            print("🧪 DRY-RUN ativo: mensagem montada, mas NÃO enviada ao WhatsApp.")
            sucesso = None
        else:
            sucesso = await send_whatsapp_message(config.WHATSAPP_GROUP_NAME, mensagem)
        if sucesso is None:
            pass
        elif sucesso:
            print(f"✅ Mensagem enviada para '{config.WHATSAPP_GROUP_NAME}'!")
        else:
            print(f"❌ Falha ao enviar mensagem. Verifique os logs acima.")
    except Exception as e:
        print(f"❌ Erro ao enviar WhatsApp: {e}")
        import traceback
        traceback.print_exc()

    _banner(f"Robô finalizado com sucesso — {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}")


if __name__ == "__main__":
    asyncio.run(main())
