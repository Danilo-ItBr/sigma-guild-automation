import asyncio
import json
import os
from datetime import datetime, timedelta, date
import gspread
from playwright.async_api import async_playwright
import config

TARGET_SHEET_NAME = config.SHEET_DOACOES

def get_target_date_info():
    """Calcula a data D-1 (ontem)."""
    now = datetime.now()
    yesterday = now - timedelta(days=1)
    
    # Formato como aparece na tag <i>: DD/MM (ex: "08/11")
    game_date_str = yesterday.strftime("%d/%m")
    
    # Formato completo para salvar na planilha (ex: "08/11/2026")
    full_date_str = yesterday.strftime("%d/%m/%Y")
    
    return game_date_str, full_date_str

async def find_player_page(browser):
    """
    Encontra a aba do Sigma Project.
    Prefere a aba do jogador da conta ativa (config.TARGET_PLAYER); se não achar,
    cai para a primeira aba do jogo. Isso evita ler a guilda da outra conta.
    """
    candidatas = []
    for context in browser.contexts:
        for page in context.pages:
            try:
                title = await page.title()
                if "sigma" in title.lower() or "sigma" in page.url.lower():
                    candidatas.append((title, page))
            except Exception:
                continue

    alvo = (config.TARGET_PLAYER or "").casefold()
    if alvo:
        for title, page in candidatas:
            if alvo in title.casefold():
                return page

    return candidatas[0][1] if candidatas else None

async def navigate_to_treasury(page):
    """Navega pelos menus: Mundo -> Guilda -> REGISTRO -> tesouro."""
    print("Verificando estado atual da tela...")
    is_dossie_open = await page.evaluate('''() => {
        const aside = document.querySelector("aside.dossie");
        return aside && aside.offsetParent !== null;
    }''')
    
    if not is_dossie_open:
        await close_blocking_popups(page)
        print("1. Abrindo menu 'Mundo'...")
        mundo_btn = page.locator('button:has-text("MUNDO"), button[title*="Mundo" i], button.hud-grupo-botao:has-text("Mundo")')
        if await mundo_btn.count() > 0:
            await mundo_btn.first.click()
            await page.wait_for_timeout(1000)
            
            print("2. Clicando em 'Guilda'...")
            await page.evaluate('''() => {
                const all = Array.from(document.querySelectorAll('*'));
                const g = all.find(el => el.innerText && el.innerText.trim().startsWith('Guilda') && el.tagName !== 'SPAN');
                if (g) g.click();
            }''')
            await page.wait_for_timeout(2000)

    # 3. Clicar em REGISTRO
    print("3. Clicando em REGISTRO no menu lateral da Guilda...")
    await page.evaluate('''() => {
        const btns = Array.from(document.querySelectorAll('aside.dossie nav button, aside.dossie button'));
        const reg = btns.find(b => b.innerText && b.innerText.toLowerCase().includes('registro'));
        if (reg) {
            reg.scrollIntoView();
            reg.click();
        }
    }''')
    await page.wait_for_timeout(1500)

    # 4. Clicar em tesouro
    print("4. Clicando na sub-aba 'tesouro'...")
    await page.evaluate('''() => {
        const btns = Array.from(document.querySelectorAll('aside.dossie button, aside.dossie div[role="tab"]'));
        const tes = btns.find(b => b.innerText && b.innerText.trim().toLowerCase() === 'tesouro');
        if (tes) {
            tes.click();
        }
    }''')
    await page.wait_for_timeout(1500)
    print("Aba de tesouro aberta com sucesso!")

async def scrape_treasury_records(page, target_d1_str, full_date_str):
    """
    Extrai EXATAMENTE todos os registros de doação de D-1 exibidos pelo jogo,
    preservando repetições legítimas (ex: mesmo jogador doando várias vezes no mesmo minuto).
    """
    print(f"Extraindo todas as doações para o dia D-1 ({target_d1_str})...")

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

    filtered = []
    for item in raw_records:
        if item["d"] == target_d1_str:
            # Preserva cada linha individualmente, sem filtrar repetições de mesmo minuto
            filtered.append([full_date_str, item["h"], item["player"], item["valor"]])

    print(f"Total de registros de {target_d1_str} coletados: {len(filtered)}")
    return filtered

def save_to_google_sheets(records, target_date_str):
    """
    Anexa as doações na aba g_doacoes a partir da primeira linha em branco.
    Verifica se a data já foi inserida para evitar re-execuções duplicadas no mesmo dia.
    """
    if not records:
        print("Aviso: Nenhum registro de doação para salvar.")
        return

    print("Conectando ao Google Sheets...")
    gc = gspread.service_account(filename=config.CREDENTIALS_FILE)
    sh = gc.open_by_key(config.SPREADSHEET_ID)

    try:
        worksheet = sh.worksheet(TARGET_SHEET_NAME)
        print(f"Aba '{TARGET_SHEET_NAME}' encontrada.")
    except gspread.exceptions.WorksheetNotFound:
        print(f"Criando nova aba '{TARGET_SHEET_NAME}'...")
        worksheet = sh.add_worksheet(title=TARGET_SHEET_NAME, rows="1000", cols="10")

    existing_values = worksheet.get_all_values()
    header = ["data", "hora", "jogador", "doou"]

    # 1. Se a planilha estiver vazia, cria o cabeçalho
    if not existing_values:
        print("Adicionando linha de cabeçalho...")
        worksheet.append_row(header)
        existing_values = [header]
    elif existing_values[0] != header:
        # Se a primeira linha não for o cabeçalho, insere no topo
        worksheet.insert_row(header, index=1)
        existing_values.insert(0, header)

    # 2. Se já existirem dados dessa data específica (ex: 08/11/2026), removemos as linhas antigas
    # dessa data antes de re-inserir a lista completa e correta
    dates_in_sheet = [row[0] for row in existing_values[1:] if len(row) > 0]
    
    if target_date_str in dates_in_sheet:
        print(f"Dados da data {target_date_str} já existem na planilha. Atualizando a lista completa...")
        # Mantém apenas as linhas que NÃO são dessa data
        filtered_rows = [row for row in existing_values[1:] if len(row) > 0 and row[0] != target_date_str]
        all_to_write = [header] + filtered_rows + records
        worksheet.clear()
        worksheet.update(all_to_write, "A1")
        print(f"Sucesso! Planilha atualizada com todas as {len(records)} doações de {target_date_str}.")
    else:
        # Se for um dia novo, apenas anexa ao final a partir da primeira linha em branco
        worksheet.append_rows(records)
        print(f"Sucesso! {len(records)} novas linhas anexadas à aba '{TARGET_SHEET_NAME}'.")

async def close_guild_modal(page):
    """Fecha o modal de Registro e o painel da Guilda para deixar a tela limpa."""
    for _ in range(3):
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(400)
        state = await _guild_panel_state(page)
        if not state["open"]:
            break


# ─────────────────────────────────────────────────────────────────────────────
# Coleta robusta do REGISTRO (todas as datas visíveis no log da guilda)
# ─────────────────────────────────────────────────────────────────────────────

BACKUP_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backups")


async def _guild_panel_state(page):
    """Lê o estado do painel da guilda na nova UI."""
    return await page.evaluate('''() => {
        const btns = Array.from(document.querySelectorAll('button'));
        const hasMembros = btns.some(b =>
            b.offsetParent !== null && b.innerText &&
            /^(MEMBROS|GUILDA)$/i.test(b.innerText.trim())
        );
        const dlg = document.querySelector('div.cla-dlg[aria-label="Registro da guilda"]');
        return {
            open: hasMembros,
            visible: hasMembros,
            navGuild: hasMembros,
            entries: dlg ? dlg.querySelectorAll('div.cla-lin.cla-glog').length : 0
        };
    }''')


async def close_blocking_popups(page):
    """Fecha anúncios/modais (anuncio-fundo, rw-fundo) que bloqueiam cliques na HUD."""
    for _ in range(4):
        btns = page.locator(
            'button.anuncio-fechar, div.anuncio-fundo button:has-text("Fechar"), '
            'div.rw-fundo button:has-text("Fechar"), div.rw-fundo button:has-text("×"), '
            '[role="dialog"][aria-modal="true"] button:has-text("Fechar")'
        )
        clicked = False
        for idx in range(await btns.count()):
            b = btns.nth(idx)
            try:
                if await b.is_visible():
                    await b.click(timeout=1500)
                    clicked = True
                    await page.wait_for_timeout(300)
            except Exception:
                pass
        if not clicked:
            break


async def ensure_guild_panel(page, timeout_s=20):
    """
    Garante que o painel da GUILDA (com o menu lateral) está aberto.
    Um 'aside.dossie' aberto pode ser a gaveta de Ajustes — por isso valida o menu.
    """
    # Fecha a gaveta de ajustes, que já deixou o robô operando no painel errado
    await page.evaluate('''() => {
        const f = document.querySelector('button.hud-gaveta-fechar');
        if (f) f.click();
    }''')
    await page.wait_for_timeout(500)

    state = await _guild_panel_state(page)
    if state["open"] and state["visible"] and state["navGuild"]:
        return True

    await close_blocking_popups(page)
    print("1. Abrindo menu 'Mundo'...")
    mundo = page.locator('button:has-text("MUNDO"), button[title*="Mundo" i], button.hud-grupo-botao:has-text("Mundo")')
    if await mundo.count() == 0:
        raise RuntimeError("Botão 'Mundo' não encontrado na tela do jogo.")
    await mundo.first.click()
    await page.wait_for_timeout(1200)

    print("2. Clicando em 'Guilda'...")
    clicked = await page.evaluate('''() => {
        const all = Array.from(document.querySelectorAll('*'));
        const g = all.find(el =>
            el.offsetParent !== null &&
            el.innerText && el.innerText.trim().startsWith('Guilda') && el.tagName !== 'SPAN'
        );
        if (g) { g.click(); return true; }
        return false;
    }''')
    if not clicked:
        raise RuntimeError("Item 'Guilda' não encontrado no menu Mundo.")

    for _ in range(max(1, int(timeout_s))):
        await page.wait_for_timeout(1000)
        state = await _guild_panel_state(page)
        if state["open"] and state["visible"] and state["navGuild"]:
            print("✅ Painel da Guilda aberto.")
            return True

    raise RuntimeError("O painel da Guilda não abriu dentro do tempo esperado.")


async def open_registro_list(page, timeout_s=20):
    """
    Abre GUILDA -> VER TUDO (Registro da guilda) -> aba 'Tesouro' e espera carregar.
    Levanta erro se a lista não aparecer, em vez de seguir com zero linhas.
    """
    await ensure_guild_panel(page, timeout_s)

    dlg = page.locator('div.cla-dlg[aria-label="Registro da guilda"]')
    if await dlg.count() == 0:
        # Garante que estamos na aba GUILDA (onde fica o botão VER TUDO)
        guilda_tab = page.locator('button:has-text("GUILDA")').first
        if await guilda_tab.count() > 0:
            await guilda_tab.click()
            await page.wait_for_timeout(800)

        print("3. Clicando em 'VER TUDO >' no REGISTRO...")
        ver_tudo = page.locator('button:has-text("VER TUDO")').first
        if await ver_tudo.count() == 0:
            raise RuntimeError("Botão 'VER TUDO' não encontrado no painel da Guilda.")
        await ver_tudo.click()
        await page.wait_for_timeout(1200)

    if await dlg.count() == 0:
        raise RuntimeError("Modal 'Registro da guilda' não abriu.")

    print("4. Clicando na aba 'Tesouro'...")
    tesouro_tab = dlg.locator('button:has-text("Tesouro"), [role="tab"]:has-text("Tesouro")').first
    if await tesouro_tab.count() == 0:
        raise RuntimeError("Aba 'Tesouro' não encontrada em 'Registro da guilda'.")
    await tesouro_tab.click()

    for _ in range(max(1, int(timeout_s))):
        await page.wait_for_timeout(1000)
        entries = await dlg.evaluate("el => el.querySelectorAll('div.cla-lin.cla-glog').length")
        if entries > 0:
            print(f"✅ Lista de registros carregada ({entries} eventos).")
            return True

    raise RuntimeError("A lista do REGISTRO ficou vazia: a coleta foi abortada sem alterar a planilha.")


async def collect_log_donations(page):
    """
    Extrai TODAS as doações visíveis no log da guilda (o jogo mantém ~200 eventos,
    cerca de 15 dias), não apenas ontem/hoje.
    Retorna lista de dicts: {data: 'dd/mm', hora, jogador, valor}.

    IMPORTANTE: cada linha do log vale uma doação. O jogo repete entradas
    idênticas (mesmo jogador, mesma hora, mesmo valor) quando o jogador doou
    várias vezes, e isso é dado real — NÃO deduplicar nem agrupar linhas iguais.
    """
    records = await page.evaluate(r'''() => {
        const out = [];
        for (const i of document.querySelectorAll('div.cla-dlg[aria-label="Registro da guilda"] div.cla-lin.cla-glog i')) {
            const next = i.nextElementSibling;
            if (!next || !next.innerText || !next.innerText.includes('doou')) continue;

            const parts = i.innerText.trim().split(',');
            const d = parts[0] ? parts[0].trim() : '';
            const h = parts[1] ? parts[1].trim() : '';
            if (!/^\d{2}\/\d{2}$/.test(d)) continue;

            const bTags = Array.from(next.querySelectorAll('b')).map(b => b.innerText.trim());
            const player = bTags[0] || '';
            const valor = bTags[1] || '';
            if (!player || !valor) continue;

            out.push({ data: d, hora: h, jogador: player, valor: valor });
        }
        return out;
    }''')

    if not records:
        raise RuntimeError("Nenhuma doação encontrada no REGISTRO: coleta abortada sem alterar a planilha.")

    print(f"✅ {len(records)} doações lidas do log da guilda.")
    return records


def _full_date_from_game(dd_mm, today=None):
    """Converte 'dd/mm' (sem ano) em 'dd/mm/AAAA', assumindo o ano corrente ou o anterior."""
    today = today or date.today()
    try:
        dia, mes = (int(x) for x in dd_mm.split("/"))
    except ValueError:
        return None
    for ano in (today.year, today.year - 1):
        try:
            cand = date(ano, mes, dia)
        except ValueError:
            continue
        if cand <= today:
            return cand.strftime("%d/%m/%Y")
    return None


def group_donations_by_full_date(records, today=None, skip_oldest=True):
    """
    Agrupa as doações por data completa.
    A data mais antiga do log pode estar cortada pelo limite de ~200 eventos,
    então por padrão ela é ignorada e as linhas já existentes na planilha são mantidas.
    """
    today = today or date.today()
    by_day = {}
    for r in records:
        by_day.setdefault(r["data"], []).append(r)

    # Ordena do mais antigo para o mais recente
    def _key(dd_mm):
        d = _full_date_from_game(dd_mm, today)
        return datetime.strptime(d, "%d/%m/%Y") if d else datetime.min

    dias = sorted(by_day.keys(), key=_key)
    ignorado = None
    if skip_oldest and len(dias) > 1:
        ignorado = dias[0]
        dias = dias[1:]

    grouped = {}
    for dd_mm in dias:
        full = _full_date_from_game(dd_mm, today)
        if not full:
            continue
        grouped[full] = [
            [full, r["hora"], r["jogador"], r["valor"]]
            for r in by_day[dd_mm]
        ]

    if ignorado:
        print(f"ℹ️ Data mais antiga do log ({ignorado}) ignorada (pode estar truncada pelo limite do jogo).")

    return grouped


def _backup_sheet_values(values):
    """Salva uma cópia local do conteúdo atual da aba antes de qualquer escrita."""
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(BACKUP_DIR, f"{config.SHEET_DOACOES}_{stamp}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(values, f, ensure_ascii=False, indent=1)
    return path


def sync_donations_to_sheets(records_by_date, force=False):
    """
    Sincroniza as datas coletadas na aba g_doacoes SEM apagar o restante.
    - Não usa clear(): a planilha nunca fica vazia no meio do processo.
    - Datas sem registros não são tocadas.
    - Uma data nunca é substituída por uma leitura menor que a já gravada
      (proteção contra leitura parcial do log), salvo force=True.
    - Faz backup local antes de escrever.
    - Ignora datas anteriores a config.DATA_MINIMA, quando definida no perfil.
    """
    if config.DATA_MINIMA:
        ignoradas = []
        for dt in list(records_by_date.keys()):
            try:
                quando = datetime.strptime(dt, "%d/%m/%Y").date()
            except ValueError:
                continue
            if quando < config.DATA_MINIMA:
                ignoradas.append(dt)
                del records_by_date[dt]
        if ignoradas:
            print(f"   • {len(ignoradas)} data(s) anteriores a "
                  f"{config.DATA_MINIMA.strftime('%d/%m/%Y')} ignorada(s): "
                  f"{', '.join(sorted(ignoradas))}")

    if not records_by_date:
        raise RuntimeError("Nada para sincronizar: a planilha não foi alterada.")

    gc = gspread.service_account(filename=config.CREDENTIALS_FILE)
    sh = gc.open_by_key(config.SPREADSHEET_ID)

    try:
        worksheet = sh.worksheet(TARGET_SHEET_NAME)
    except gspread.exceptions.WorksheetNotFound:
        worksheet = sh.add_worksheet(title=TARGET_SHEET_NAME, rows="1000", cols="10")

    existing = worksheet.get_all_values()
    header = ["data", "hora", "jogador", "doou"]
    if not existing:
        existing = [header]
    elif [c.strip() for c in existing[0]] != header:
        existing.insert(0, header)

    old_rows = [r for r in existing[1:] if r and any(str(c).strip() for c in r)]

    # Proteção: nunca trocar uma data por uma leitura menor que a já gravada
    existentes_por_data = {}
    for r in old_rows:
        existentes_por_data[r[0].strip()] = existentes_por_data.get(r[0].strip(), 0) + 1

    descartadas = {}
    for dt in list(records_by_date.keys()):
        atual = existentes_por_data.get(dt, 0)
        novo = len(records_by_date[dt])
        if not force and atual > novo:
            descartadas[dt] = (atual, novo)
            del records_by_date[dt]

    if descartadas:
        for dt, (atual, novo) in sorted(descartadas.items()):
            print(f"⚠️ {dt}: leitura trouxe {novo} registros, menos que os {atual} já gravados. "
                  f"Data mantida como estava (provável leitura parcial).")

    if not records_by_date:
        raise RuntimeError(
            "Todas as datas lidas vieram menores que o já gravado: leitura parcial detectada. "
            "A planilha não foi alterada."
        )

    dates_to_update = set(records_by_date.keys())
    preserved = [r for r in old_rows if r[0].strip() not in dates_to_update]

    new_rows = []
    for dt, rows in records_by_date.items():
        if not rows:
            continue
        new_rows.extend(rows)
        print(f"   • {dt}: {len(rows)} doações sincronizadas.")

    final = [header] + preserved + new_rows
    backup = _backup_sheet_values(existing)

    worksheet.update(final, "A1")
    if len(existing) > len(final):
        worksheet.delete_rows(len(final) + 1, len(existing))

    print(f"✅ Planilha '{TARGET_SHEET_NAME}' sincronizada: {len(dates_to_update)} datas, "
          f"{len(new_rows)} doações (backup em {os.path.basename(backup)}).")
    return {"datas": len(dates_to_update), "doacoes": len(new_rows), "backup": backup}


async def collect_and_sync_donations(page):
    """
    Fluxo único usado por main.py, main_hoje.py e fechamento_manual.py:
    abre o REGISTRO, lê todas as doações do log e sincroniza sem apagar dados.
    Levanta RuntimeError se a tela não carregar ou nada for encontrado.
    """
    await open_registro_list(page)
    records = await collect_log_donations(page)
    grouped = group_donations_by_full_date(records)
    if not grouped:
        raise RuntimeError("Log lido, mas nenhuma data válida foi encontrada.")
    return sync_donations_to_sheets(grouped)

async def main():
    game_d1_str, full_date_str = get_target_date_info()
    print("=" * 60)
    print(f"Iniciando Coleta Sigma Project - {config.CONTA_NOME}")
    print(f"Data Alvo D-1: {game_d1_str} ({full_date_str}) | Destino: Aba '{TARGET_SHEET_NAME}'")
    print("=" * 60)

    async with async_playwright() as p:
        try:
            browser = await p.chromium.connect_over_cdp(config.CDP_URL)
        except Exception as e:
            print(f"Erro ao conectar ao Chrome na porta {config.CDP_URL}: {e}")
            return

        page = await find_player_page(browser)
        if not page:
            print("Erro: Janela do Sigma Project não foi encontrada.")
            return

        print(f"Conectado com sucesso à janela: '{await page.title()}'")

        try:
            # 1. Navega até tesouro
            await navigate_to_treasury(page)

            # 2. Coleta os dados de ontem (todas as 17 ocorrências)
            records = await scrape_treasury_records(page, game_d1_str, full_date_str)

            # 3. Salva no Google Sheets
            save_to_google_sheets(records, full_date_str)

            # 4. Fecha a janela da guilda
            await close_guild_modal(page)
            print("=" * 60)
            print("Coleta finalizada com sucesso!")
            print("=" * 60)

        except Exception as e:
            print(f"Erro durante o processo: {e}")
            import traceback
            traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(main())
