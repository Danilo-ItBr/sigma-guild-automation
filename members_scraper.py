import asyncio
import gspread
from playwright.async_api import async_playwright
import config

TARGET_SHEET_MEMBROS = config.SHEET_MEMBROS


async def navigate_to_members(page):
    """
    Navega para a aba MEMBROS dentro do painel da Guilda.
    Se o painel ainda não estiver aberto, abre via Mundo -> Guilda primeiro.
    """
    print("Verificando se o painel da Guilda está aberto...")
    # Fecha a gaveta de Ajustes, que também usa 'aside.dossie' e já confundiu o robô
    await page.evaluate('''() => {
        const f = document.querySelector('button.hud-gaveta-fechar');
        if (f) f.click();
    }''')
    await page.wait_for_timeout(400)

    is_guild_open = await page.evaluate('''() => {
        const btns = Array.from(document.querySelectorAll('button'));
        return btns.some(b => b.offsetParent !== null && b.innerText && b.innerText.trim() === 'MEMBROS');
    }''')

    if not is_guild_open:
        from scraper import close_blocking_popups
        await close_blocking_popups(page)
        print("1. Abrindo menu 'Mundo'...")
        mundo_btn = page.locator('button.hud-grupo-botao:has-text("MUNDO"), button:has-text("MUNDO")')
        if await mundo_btn.count() > 0:
            await mundo_btn.first.click()
            await page.wait_for_timeout(1000)

            print("2. Clicando em 'Guilda'...")
            await page.evaluate('''() => {
                const all = Array.from(document.querySelectorAll('*'));
                const g = all.find(el =>
                    el.offsetParent !== null &&
                    el.innerText &&
                    el.innerText.trim().startsWith('Guilda') &&
                    el.tagName !== 'SPAN'
                );
                if (g) g.click();
            }''')
            await page.wait_for_timeout(2000)

    print("3. Clicando em 'MEMBROS'...")
    await page.locator('button:has-text("MEMBROS")').first.click()

    # Confirma que os cards de membros (button.cla-lin.cla-gm) carregaram
    for _ in range(15):
        await page.wait_for_timeout(1000)
        linhas = await page.evaluate("() => document.querySelectorAll('button.cla-lin.cla-gm').length")
        if linhas > 0:
            print(f"Aba MEMBROS aberta ({linhas} membros).")
            return True

    raise RuntimeError("A aba MEMBROS não carregou nenhum membro.")


async def scrape_all_members(page):
    """
    Extrai a lista completa de membros da guilda na aba MEMBROS.
    Faz scroll para garantir que todos os membros (mesmo os de baixo) sejam carregados.
    Retorna lista de dicts com: membro, cargo, nivel, hoje, esta_semana, visto.
    """
    print("Iniciando extração dos membros...")

    # Nova UI: cada membro é um card button.cla-lin.cla-gm com Nome / Nível / XP semana
    members = await page.evaluate(r'''() => {
        const cards = Array.from(document.querySelectorAll('button.cla-lin.cla-gm'));
        const result = [];
        for (const card of cards) {
            const lines = (card.innerText || '').split('\n').map(s => s.trim()).filter(Boolean);
            if (!lines.length) continue;
            result.push({
                nome: lines[0],
                cargo: 'Membro',
                nivel: lines[1] || '',
                hoje: '',
                esta_semana: lines[2] || '',
                visto: ''
            });
        }
        return result;
    }''')
    print(f"Total de membros extraídos: {len(members)}")
    return members

async def _fallback_scrape_members(page):
    """Extração alternativa usando JS mais simples."""
    return await page.evaluate(r'''() => {
        const result = [];
        const linhas = Array.from(document.querySelectorAll('div.guilda-linha'));
        for (const r of linhas) {
            const btn = r.querySelector('button.guilda-nome-perfil, b');
            if (!btn) continue;
            const nome = btn.innerText.trim().split('\n')[0].trim();
            if (!nome) continue;
            const rawTexts = r.innerText.split('\n').map(s => s.trim()).filter(Boolean);
            result.push({ nome, cargo: '', raw: rawTexts });
        }
        return result;
    }''')


def save_members_to_sheets(members):
    """
    Salva/substitui a lista de membros na aba g_membros.
    Sempre sobrescreve (a lista é a fonte de verdade mais recente).
    """
    if not members:
        print("Aviso: Nenhum membro para salvar.")
        return

    print(f"Salvando {len(members)} membros no Google Sheets (aba '{TARGET_SHEET_MEMBROS}')...")
    gc = gspread.service_account(filename=config.CREDENTIALS_FILE)
    sh = gc.open_by_key(config.SPREADSHEET_ID)

    try:
        ws = sh.worksheet(TARGET_SHEET_MEMBROS)
    except gspread.exceptions.WorksheetNotFound:
        print(f"Criando nova aba '{TARGET_SHEET_MEMBROS}'...")
        ws = sh.add_worksheet(title=TARGET_SHEET_MEMBROS, rows="200", cols="10")

    header = ["membro", "cargo", "nivel", "hoje", "esta_semana", "visto"]
    rows = [header]
    for m in members:
        rows.append([
            m.get('nome', ''),
            m.get('cargo', ''),
            m.get('nivel', ''),
            m.get('hoje', ''),
            m.get('esta_semana', ''),
            m.get('visto', '')
        ])

    ws.clear()
    ws.update(rows, "A1")
    print(f"Aba '{TARGET_SHEET_MEMBROS}' atualizada com {len(members)} membros.")


async def scrape_and_save_members(page):
    """
    Função principal: navega até MEMBROS, extrai e salva na planilha.
    Recebe a 'page' já conectada ao Chrome via CDP.
    """
    await navigate_to_members(page)
    members = await scrape_all_members(page)
    save_members_to_sheets(members)
    return members


# ── Teste isolado ────────────────────────────────────────────────────────────
async def _test():
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        try:
            browser = await p.chromium.connect_over_cdp(config.CDP_URL)
        except Exception as e:
            print(f"Erro ao conectar ao Chrome: {e}")
            return
        # Encontra a página do jogo
        page = None
        for ctx in browser.contexts:
            for pg in ctx.pages:
                try:
                    t = await pg.title()
                    if "sigma" in t.lower() or "sigma" in pg.url.lower():
                        page = pg
                        break
                except Exception:
                    continue
            if page:
                break
        if not page:
            print("Página do Sigma Project não encontrada.")
            return
        members = await scrape_and_save_members(page)
        for m in members:
            print(m)


if __name__ == "__main__":
    asyncio.run(_test())
