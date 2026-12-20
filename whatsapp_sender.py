import asyncio
import io
import os
import re
import sys
from playwright.async_api import async_playwright
import config

def _ensure_utf8_console():
    """
    Saída UTF-8 no Windows: o nome do grupo tem emoji e o console usa cp1252.
    Só embrulha a saída se ela ainda não estiver em UTF-8 — embrulhar de novo
    fecha o buffer original e derruba quem importou este módulo.
    """
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if not stream or not hasattr(stream, "buffer"):
            continue
        if (getattr(stream, "encoding", "") or "").lower() == "utf-8":
            continue
        setattr(sys, stream_name, io.TextIOWrapper(stream.buffer, encoding="utf-8", errors="replace"))

WHATSAPP_PROFILE_DIR = os.path.join(os.path.dirname(__file__), "whatsapp_profile")


async def send_whatsapp_message(target_group, message_text, verificar_apenas=False):
    """Envia a mensagem para o grupo especificado usando a sessão salva.

    verificar_apenas=True abre o WhatsApp, localiza o grupo e confere o cabeçalho
    da conversa, sem digitar nem enviar nada (usado em teste).
    """
    print(f"Abrindo WhatsApp para enviar mensagem no grupo: '{target_group}'...")

    async with async_playwright() as p:
        # headless=False é obrigatório: no modo oculto o Chrome atual não consegue
        # ler os cookies criptografados do perfil e o WhatsApp abre na tela de QR.
        browser = await p.chromium.launch_persistent_context(
            user_data_dir=WHATSAPP_PROFILE_DIR,
            headless=False,
            channel="chrome",
            args=["--no-sandbox", "--disable-notifications"]
        )

        page = browser.pages[0] if browser.pages else await browser.new_page()
        await page.goto("https://web.whatsapp.com")

        try:
            # 1. Aguarda a lista lateral de conversas carregar (#side)
            print("Carregando conversas do WhatsApp (#side)...")
            await page.wait_for_selector("#side", timeout=45000)
            await page.wait_for_timeout(3000)

            # 2. Localiza o campo de busca dentro de #side
            search_query = re.sub(r'[^\w\s-]', '', target_group).strip()
            print(f"Buscando por: '{search_query}'...")

            # Fecha popups/tooltips/dicas do WhatsApp que possam interceptar cliques
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(500)

            search_box = page.locator('#side div[contenteditable="true"], #side [role="textbox"]').first
            try:
                await search_box.click(force=True, timeout=5000)
            except Exception:
                await search_box.focus()
            await page.wait_for_timeout(500)

            # Limpa qualquer texto anterior
            await page.keyboard.press("Control+A")
            await page.keyboard.press("Backspace")

            # Digita o nome do grupo na busca
            await search_box.fill(search_query)
            await page.wait_for_timeout(3000)

            # 3. Localiza e clica no grupo na lista de resultados
            # Procura por elementos dentro de #side que contenham o texto do grupo
            group_locator = page.locator(f'#side span[title*="{search_query}"], #side div[role="listitem"] span:has-text("{search_query}")').first
            if await group_locator.count() > 0:
                print(f"Grupo '{search_query}' encontrado na lista. Clicando...")
                await group_locator.click()
            else:
                print(f"Pressionando Enter no resultado da busca para '{search_query}'...")
                await page.keyboard.press("Enter")

            await page.wait_for_timeout(3000)

            # 3. Confere em qual conversa realmente caiu antes de digitar
            def _norm(texto):
                return re.sub(r"[^\w]", "", texto or "").casefold()

            cabecalho = await page.evaluate("""() => {
                const h = document.querySelector('#main header');
                return h ? (h.innerText || '').split('\\n')[0] : '';
            }""")
            if _norm(cabecalho) != _norm(target_group):
                print(f"❌ A conversa aberta é '{cabecalho}', não '{target_group}'. "
                      f"Mensagem NÃO enviada.")
                return False

            if verificar_apenas:
                print(f"✅ Grupo correto localizado: '{cabecalho}' (nada foi enviado).")
                return True

            # 4. Localiza a caixa de mensagem do chat ativo
            print("Localizando caixa de mensagem do chat...")
            msg_box = page.locator(
                '#main footer div[contenteditable="true"], footer div[contenteditable="true"], div[data-tab="10"], div[data-tab="6"]'
            ).last
            await msg_box.wait_for(state="visible", timeout=10000)
            await msg_box.click(force=True)
            await page.wait_for_timeout(500)

            # Contagem prévia de mensagens enviadas para conferência
            # (WhatsApp Web não usa mais a classe .message-out; usa data-id/tail-out)
            qtd_antes = await page.locator('#main div[data-id]').count()

            # 5. Digita a mensagem com quebras de linha (Shift+Enter)
            lines = message_text.split("\n")
            for i, line in enumerate(lines):
                if line:
                    await page.keyboard.type(line, delay=5)
                if i < len(lines) - 1:
                    await page.keyboard.down("Shift")
                    await page.keyboard.press("Enter")
                    await page.keyboard.up("Shift")

            await page.wait_for_timeout(1000)

            # 6. Envia a mensagem (tenta botão de enviar do WhatsApp ou Enter)
            send_btn = page.locator('#main footer button[aria-label*="Enviar"], #main footer span[data-icon="send"]').last
            if await send_btn.count() > 0:
                print("Clicando no botão Enviar do WhatsApp...")
                await send_btn.click()
            else:
                print("Pressionando Enter para enviar...")
                await page.keyboard.press("Enter")

            # Aguarda a mensagem de fato aparecer no chat (novo div[data-id])
            enviou_com_sucesso = False
            for tentativa in range(5):
                await page.wait_for_timeout(1500)
                qtd_depois = await page.locator('#main div[data-id]').count()
                if qtd_depois > qtd_antes:
                    enviou_com_sucesso = True
                    break
                # Se ainda não subiu, tenta dar Enter novamente na caixa
                print(f"Tentando reenviar Enter (tentativa {tentativa + 1}/5)...")
                await page.keyboard.press("Enter")

            if not enviou_com_sucesso:
                print(f"❌ Atenção: A mensagem não apareceu no chat do grupo '{target_group}'.")
                return False

            # 7. Lê o estado real da mensagem (Enviada / Entregue / Lida).
            # "Enviada" com um traço significa que os aparelhos não receberam:
            # normalmente a sessão do WhatsApp Web está dessincronizada do celular.
            status = await page.evaluate("""() => {
                const saidas = [...document.querySelectorAll('#main span[data-icon="tail-out"]')];
                if (!saidas.length) return null;
                let bloco = saidas[saidas.length - 1];
                for (let i = 0; i < 8 && bloco; i++, bloco = bloco.parentElement) {
                    if (bloco.getAttribute('role') === 'row') break;
                }
                const pai = bloco || document.body;
                const rot = [...pai.querySelectorAll('[aria-label]')]
                    .map(e => e.getAttribute('aria-label')).filter(Boolean);
                const achado = rot.find(x => /Enviad|Entreg|Lida/i.test(x));
                return achado ? achado.trim() : null;
            }""")
            if status and "enviad" in status.casefold():
                print(f"⚠️ Mensagem postada no grupo '{target_group}', mas o estado é "
                      f"'{status}': nenhum aparelho confirmou o recebimento. "
                      f"Provável sessão do WhatsApp Web dessincronizada — saia do "
                      f"dispositivo no celular e escaneie o QR de novo.")
            elif status:
                print(f"✅ Mensagem enviada no grupo '{target_group}' — estado: {status}.")
            else:
                print(f"✅ Mensagem postada no grupo '{target_group}' (estado não legível).")
            return True

        except Exception as e:
            print(f"❌ Erro ao enviar mensagem no WhatsApp: {e}")
            import traceback
            traceback.print_exc()
            return False
        finally:
            await browser.close()


if __name__ == "__main__":
    _ensure_utf8_console()
    test_msg = (f"\U0001F916 *Teste de Integra\u00e7\u00e3o do Rob\u00f4 Sigma Guilda*\n"
                f"Conex\u00e3o com o WhatsApp realizada com sucesso no grupo "
                f"{config.WHATSAPP_GROUP_NAME}!")
    asyncio.run(send_whatsapp_message(config.WHATSAPP_GROUP_NAME, test_msg))
