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
    navigate_to_treasury,
    close_guild_modal,
)

TARGET_SHEET_NAME = "g_doacoes"


def _banner(titulo: str):
    sep = "=" * 60
    print(f"\n{sep}")
    print(f"  {titulo}")
    print(f"{sep}")


def launch_game_if_closed():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    bat_path = os.path.join(base_dir, "Abrir_Sigma_Robo.bat")
    print(f"🚀 O jogo estava fechado. Disparando inicialização automática: {bat_path}")
    try:
        subprocess.Popen(
            ["cmd.exe", "/c", bat_path],
            cwd=base_dir,
            creationflags=subprocess.CREATE_NEW_CONSOLE
        )
        return True
    except Exception as e:
        print(f"❌ Erro ao disparar o Abrir_Sigma_Robo.bat: {e}")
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


async def scrape_donations_for_dates(page, target_dates):
    date_map = {item[0]: item[1] for item in target_dates}
    target_game_strs = list(date_map.keys())

    print(f"Extraindo doações para as datas: {', '.join(target_game_strs)}...")

    raw_records = await page.evaluate(r'''() => {
        const results = [];
        const iTags = document.querySelectorAll('aside.dossie i');
        for (const i of iTags) {
            const next = i.nextElementSibling;
            if (!next) continue;
            if (next.innerText && next.innerText.includes('doou')) {
                const iText = i.innerText.trim();
                const parts = iText.split(',');
                const d = parts[0] ? parts[0].trim() : '';
                const h = parts[1] ? parts[1].trim() : '';
                
                const bTags = Array.from(next.querySelectorAll('b')).map(b => b.innerText.trim());
                const player = bTags[0] || '';
                const valor = bTags[1] || '';
                
                results.push({ d, h, player, valor });
            }
        }
        return results;
    }''')

    records_by_date = {full_dt: [] for full_dt in date_map.values()}

    for item in raw_records:
        d = item["d"]
        if d in date_map:
            full_dt = date_map[d]
            records_by_date[full_dt].append([full_dt, item["h"], item["player"], item["valor"]])

    for dt, recs in records_by_date.items():
        print(f"  • {dt}: {len(recs)} doações encontradas.")

    return records_by_date


def save_multiple_dates_to_sheets(records_by_date):
    gc = gspread.service_account(filename=config.CREDENTIALS_FILE)
    sh = gc.open_by_key(config.SPREADSHEET_ID)

    try:
        worksheet = sh.worksheet(TARGET_SHEET_NAME)
    except gspread.exceptions.WorksheetNotFound:
        worksheet = sh.add_worksheet(title=TARGET_SHEET_NAME, rows="1000", cols="10")

    existing_values = worksheet.get_all_values()
    header = ["data", "hora", "jogador", "doou"]

    if not existing_values:
        existing_values = [header]
    elif existing_values[0] != header:
        existing_values.insert(0, header)

    current_rows = existing_values[1:]
    dates_to_update = set(records_by_date.keys())

    preserved_rows = [row for row in current_rows if len(row) > 0 and row[0] not in dates_to_update]

    new_rows = []
    for dt, recs in records_by_date.items():
        new_rows.extend(recs)

    all_to_write = [header] + preserved_rows + new_rows
    worksheet.clear()
    worksheet.update(all_to_write, "A1")
    print(f"✅ Planilha '{TARGET_SHEET_NAME}' atualizada com sucesso ({len(new_rows)} linhas sincronizadas).")


async def main():
    agora = datetime.now()
    ontem = agora - timedelta(days=1)

    hoje_game = agora.strftime("%d/%m")
    hoje_full = agora.strftime("%d/%m/%Y")

    ontem_game = ontem.strftime("%d/%m")
    ontem_full = ontem.strftime("%d/%m/%Y")

    _banner(f"Robô Sigma Guilda (FECHAMENTO SEMANAL MANUAL) — {agora.strftime('%d/%m/%Y %H:%M:%S')}")
    print("🎯 Este processo forçará o relatório oficial de FECHAMENTO SEMANAL.")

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
            members = await scrape_and_save_members(page)
            print(f"✅ {len(members)} membros atualizados em 'g_membros'.")

            _banner("Passo 3/7 — Coletando doações do Tesouro (Ontem + Hoje)")
            await navigate_to_treasury(page)

            target_dates = [
                (ontem_game, ontem_full),
                (hoje_game, hoje_full)
            ]
            records_by_date = await scrape_donations_for_dates(page, target_dates)
            save_multiple_dates_to_sheets(records_by_date)

            _banner("Passo 4/7 — Fechando painel da Guilda")
            await close_guild_modal(page)
            print("✅ Painel da guilda fechado (o jogo permanece aberto na tela).")

        except Exception as e:
            print(f"❌ Erro durante coleta dos dados: {e}")
            import traceback
            traceback.print_exc()
            print("⚠️  Continuando com dados existentes na planilha...")

    # ── Consolidação FORÇANDO FECHAMENTO ─────────────────────────────────────
    _banner("Passo 5/7 — Consolidando o FECHAMENTO SEMANAL")
    try:
        consolidation = consolidate_weekly(force_fechamento=True)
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
        mensagem = build_weekly_message(consolidation)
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
