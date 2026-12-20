from datetime import datetime, timedelta, date
import gspread
import config

SHEET_DOACOES  = config.SHEET_DOACOES
SHEET_MEMBROS  = config.SHEET_MEMBROS


def _parse_valor(valor_str: str) -> int:
    """
    Converte '1.000.000' → 1000000, '300.000' → 300000, etc.
    Remove pontos e converte para inteiro.
    """
    if not valor_str:
        return 0
    return int(str(valor_str).replace(".", "").replace(",", "").strip())


def get_consolidation_week_range(reference_date=None, force_fechamento=False):
    """
    Regra de Negócio do Ciclo da Guilda:
    - Se force_fechamento=True:
        Força a emissão do FECHAMENTO DA SEMANA (segunda a domingo).
        Se hoje for domingo (final do ciclo), fecha a semana que está terminando hoje.
        Se hoje for segunda-feira, fecha a semana anterior encerrada ontem.
        Tipo: 'fechamento'
    - Se hoje for SEGUNDA-FEIRA (weekday == 0):
        Consolida a SEMANA ANTERIOR FECHADA (segunda passada a domingo passado).
        Tipo: 'fechamento'
    - Se hoje for de TERÇA a DOMINGO (weekday 1 a 6):
        Consolida a SEMANA ATUAL em tempo real (segunda desta semana até o próximo domingo).
        Tipo: 'em_andamento'
    """
    ref = reference_date or date.today()
    weekday = ref.weekday()  # Monday = 0, Sunday = 6

    if force_fechamento:
        if weekday == 6:  # Domingo à noite: fecha o ciclo desta semana que termina hoje
            monday = ref - timedelta(days=6)
            return monday, ref, "fechamento"
        else:  # Segunda-feira ou qualquer outro dia forçado: fecha a semana anterior
            sunday_past = ref - timedelta(days=(weekday + 1) if weekday != 0 else 1)
            monday_past = sunday_past - timedelta(days=6)
            return monday_past, sunday_past, "fechamento"

    if weekday == 0:  # Segunda-feira automática: Fechamento da semana anterior
        sunday_past = ref - timedelta(days=1)
        monday_past = sunday_past - timedelta(days=6)
        return monday_past, sunday_past, "fechamento"
    else:  # Terça a Domingo automático: Semana corrente em andamento
        monday_current = ref - timedelta(days=weekday)
        sunday_current = monday_current + timedelta(days=6)
        return monday_current, sunday_current, "em_andamento"


def consolidate_weekly(spreadsheet_id=None, credentials_file=None, meta=None, reference_date=None, force_fechamento=False):
    """
    Lê g_doacoes e g_membros, aplica a janela correta (semana anterior se for segunda-feira
    ou se force_fechamento=True, e semana atual de terça a domingo).
    """
    spreadsheet_id   = spreadsheet_id   or config.SPREADSHEET_ID
    credentials_file = credentials_file or config.CREDENTIALS_FILE
    meta             = meta             or config.META_SEMANAL

    print("Conectando ao Google Sheets para consolidação...")
    gc = gspread.service_account(filename=credentials_file)
    sh = gc.open_by_key(spreadsheet_id)

    # ── 1. Lê membros ────────────────────────────────────────────────────────
    try:
        ws_membros = sh.worksheet(SHEET_MEMBROS)
        membros_rows = ws_membros.get_all_values()
    except gspread.exceptions.WorksheetNotFound:
        print(f"⚠️ Aba '{SHEET_MEMBROS}' não encontrada. Rode members_scraper primeiro.")
        membros_rows = []

    nomes_membros = []
    vistos = set()
    for row in membros_rows:
        if not row or not row[0]:
            continue
        nome = row[0].strip()
        if nome.lower() == "membro":
            continue
        chave = _norm(nome)
        if chave in vistos:
            continue
        vistos.add(chave)
        nomes_membros.append(nome)

    print(f"Membros encontrados na planilha: {len(nomes_membros)}")

    # ── 2. Lê doações ────────────────────────────────────────────────────────
    try:
        ws_doacoes = sh.worksheet(SHEET_DOACOES)
        doacoes_rows = ws_doacoes.get_all_values()
    except gspread.exceptions.WorksheetNotFound:
        print(f"⚠️ Aba '{SHEET_DOACOES}' não encontrada.")
        doacoes_rows = []

    # ── 3. Determina janela da semana e tipo ─────────────────────────────────
    monday, sunday, tipo_relatorio = get_consolidation_week_range(reference_date, force_fechamento)
    print(f"Período de consolidação ({tipo_relatorio}): {monday.strftime('%d/%m/%Y')} a {sunday.strftime('%d/%m/%Y')}")

    # ── 4. Filtra e agrega doações do período ────────────────────────────────
    # Agrupa por nome normalizado para não separar "Platão" de "platão".
    totais: dict[str, int] = {}
    nome_exibicao: dict[str, str] = {}

    for row in doacoes_rows:
        if not row or len(row) < 4:
            continue
        data_str, _hora, jogador, valor_str = row[0], row[1], row[2], row[3]
        jogador = jogador.strip()

        if data_str.lower() == "data" or not data_str:
            continue

        try:
            data_val = datetime.strptime(data_str.strip(), "%d/%m/%Y").date()
        except ValueError:
            continue

        if not (monday <= data_val <= sunday):
            continue

        valor = _parse_valor(valor_str)
        chave = _norm(jogador)
        totais[chave] = totais.get(chave, 0) + valor
        nome_exibicao.setdefault(chave, jogador)

    # ── 5. Monta resultado ───────────────────────────────────────────────────
    membros_por_chave = {_norm(n): n for n in nomes_membros}

    resultado_membros = {}
    for nome in nomes_membros:
        total = totais.get(_norm(nome), 0)
        resultado_membros[nome] = {
            "total":  total,
            "falta":  max(0, meta - total),
            "status": _classificar(total, meta),
            "saiu":   False
        }

    # Quem doou no ciclo mas não está mais na guilda continua no fechamento:
    # a campanha é semanal e a doação foi feita durante ela.
    # Quem saiu e não doou no ciclo não entra (não aparece em `totais`).
    resultado_saidas = {}
    for chave, total in totais.items():
        if chave in membros_por_chave:
            continue
        nome = nome_exibicao.get(chave, chave)
        resultado_saidas[nome] = {
            "total":  total,
            "falta":  max(0, meta - total),
            "status": _classificar(total, meta),
            "saiu":   True
        }

    progresso_niveis = _processar_progresso_niveis(membros_rows, monday, sunday, tipo_relatorio)

    return {
        "semana":           {"inicio": monday, "fim": sunday},
        "tipo_relatorio":   tipo_relatorio,
        "membros":          resultado_membros,
        "saidas":           resultado_saidas,
        "nao_membros":      {n: d["total"] for n, d in resultado_saidas.items()},
        "progresso_niveis": progresso_niveis,
    }


def _parse_nivel(val) -> int:
    """Extrai o número inteiro do nível (ex: 'Nv 308' ou '308' -> 308)."""
    import re as _re
    m = _re.search(r"\d+", str(val or ""))
    return int(m.group(0)) if m else 0


def _processar_progresso_niveis(membros_rows, monday, sunday, tipo_relatorio):
    """
    Salva snapshot de níveis no início do ciclo semanal e, no fechamento,
    calcula a progressão (nível inicial -> atual) de cada membro que evoluiu.
    """
    import json as _json
    import os as _os

    backup_dir = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "backups")
    _os.makedirs(backup_dir, exist_ok=True)

    atuais = {}
    for row in membros_rows:
        if not row or len(row) < 3:
            continue
        nome = str(row[0]).strip()
        if not nome or nome.casefold() == "membro":
            continue
        lvl = _parse_nivel(row[2])
        if lvl > 0:
            atuais[nome] = lvl

    snap_atual = _os.path.join(backup_dir, f"niveis_{config.CONTA}_{monday.strftime('%Y-%m-%d')}.json")

    if tipo_relatorio == "em_andamento":
        if atuais and not _os.path.exists(snap_atual):
            with open(snap_atual, "w", encoding="utf-8") as f:
                _json.dump(atuais, f, ensure_ascii=False, indent=2)
        return []

    # No fechamento: garante a base da nova semana que já começou (segunda seguinte)
    nova_segunda = sunday + timedelta(days=1)
    snap_nova = _os.path.join(backup_dir, f"niveis_{config.CONTA}_{nova_segunda.strftime('%Y-%m-%d')}.json")
    if atuais and not _os.path.exists(snap_nova):
        with open(snap_nova, "w", encoding="utf-8") as f:
            _json.dump(atuais, f, ensure_ascii=False, indent=2)

    if not _os.path.exists(snap_atual):
        return []

    with open(snap_atual, "r", encoding="utf-8") as f:
        iniciais = _json.load(f)

    iniciais_norm = {_norm(k): v for k, v in iniciais.items()}
    progresso = []
    for nome, lvl_fim in atuais.items():
        lvl_ini = iniciais_norm.get(_norm(nome))
        if lvl_ini and lvl_fim > lvl_ini:
            delta = lvl_fim - lvl_ini
            progresso.append({
                "nome": nome,
                "inicio": lvl_ini,
                "fim": lvl_fim,
                "delta": delta,
                "por_dia": round(delta / 7.0, 1),
            })

    progresso.sort(key=lambda x: (-x["delta"], x["nome"].casefold()))
    return progresso


def _norm(nome: str) -> str:
    """Chave de comparação de nomes: sem espaços nas pontas e sem diferença de caixa."""
    return (nome or "").strip().casefold()


def _classificar(total: int, meta: int) -> str:
    if total >= meta:
        return "ok"
    elif total > 0:
        return "abaixo"
    else:
        return "zerado"


def _fmt(valor: int) -> str:
    return f"{valor:,}".replace(",", ".")


if __name__ == "__main__":
    resultado = consolidate_weekly()
    semana = resultado["semana"]
    print(f"\nTipo: {resultado['tipo_relatorio']} | Período: {semana['inicio'].strftime('%d/%m/%Y')} a {semana['fim'].strftime('%d/%m/%Y')}")
    print(f"\n{'Nome':<25} {'Total':>12} {'Falta':>12} {'Status'}")
    print("-" * 65)
    for nome, dados in sorted(resultado["membros"].items()):
        print(f"{nome:<25} {_fmt(dados['total']):>12} {_fmt(dados['falta']):>12} {dados['status']}")
