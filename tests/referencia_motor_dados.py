"""Os dados fixos da rede de segurança do motor de fluxo (KAWA-101, M0 do Kawa, KAWA-D6).

Monta, num banco próprio e vazio, três quadros cujos números o teste de referência
(:mod:`test_referencia_motor`) fixa:

``referencia``
    trinta semanas de fluxo (de segunda 04/05/2026 a terça 01/12/2026) com envelope,
    upstream, ponto de compromisso, retrabalho, bloqueios, descartes, abortos, classes de
    serviço, prazos, projetos, custo do atraso e duas cargas em massa (uma num minuto
    "quebrado", que o relatório de impacto descarta, e uma num minuto redondo, que ele
    mantém). As cinco últimas semanas ficam lentas e com mais chegadas, para o XmR ter o
    que acusar.
``baixa``
    quatro cartões, com uma semana vazia entre as duas entregas e sem SLE: a amostra baixa.
``vazio``
    só as colunas.

Tudo é determinístico: os identificadores são fixos, os instantes são segundos inteiros
(o PostgreSQL descarta o microssegundo) e o sorteio usa só ``random.Random(SEMENTE).random()``,
cuja sequência o Python garante entre versões. O relógio (:data:`AGORA`) e o fuso
(:data:`FUSO`, gravado na linha do workspace) são explícitos.

O mesmo gerador serve à medição de latência e memória (``tools/medir_motor.py``), com
``escala`` e ``semanas`` maiores.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

__all__ = [
    "AGORA",
    "COLUNAS",
    "FUSO",
    "INICIO",
    "JANELA_ATE",
    "JANELA_DE",
    "MUDANCA",
    "SEMENTE_DADOS",
    "Quadro",
    "montar",
]

#: O relógio de todos os cálculos: terça-feira, 01/12/2026, 12h em São Paulo.
AGORA = datetime(2026, 12, 1, 15, 0, 0, tzinfo=UTC)
#: O fuso do workspace (UTC-3, sem horário de verão desde 2019).
FUSO = "America/Sao_Paulo"
#: Segunda-feira 04/05/2026, 00h em São Paulo: a primeira semana de dados.
INICIO = datetime(2026, 5, 4, 3, 0, 0, tzinfo=UTC)
SEMANAS = 30
#: A janela dos painéis (``frm``/``to``) e a data da mudança do relatório de impacto.
JANELA_DE = "2026-06-01"
JANELA_ATE = "2026-11-30"
MUDANCA = datetime(2026, 9, 1, 3, 0, 0, tzinfo=UTC)
#: Semente dos DADOS (não é a do Monte Carlo, que é a ``20260816`` do Nagare).
SEMENTE_DADOS = 101
PRODUTO = "nagare"

#: (chave, nome, segmento, tipo, posição, ponto de compromisso, ponto de entrega)
COLUNAS: tuple[tuple[str, str, str, str, int, bool, bool], ...] = (
    ("caixa", "Caixa de entrada", "upstream", "envelope", 0, False, False),
    ("opcoes", "Opções", "upstream", "queue", 1, False, False),
    ("refinando", "Refinando", "upstream", "activity", 2, False, False),
    ("pronto", "Pronto para começar", "downstream", "queue", 3, True, False),
    ("fazendo", "Fazendo", "downstream", "activity", 4, False, False),
    ("revisao", "Aguardando revisão", "downstream", "queue", 5, False, False),
    ("testando", "Testando", "downstream", "activity", 6, False, False),
    ("entregue", "Entregue", "downstream", "done", 7, False, True),
)
_SEGMENTO = {chave: segmento for chave, _, segmento, *_ in COLUNAS}

_TAMANHO_FATOR = {"xs": 0.4, "s": 0.7, "m": 1.0, "l": 1.6, "xl": 2.4}
_CATEGORIAS_BLOQUEIO = ("dependency", "environment", "decision", "external")
_MOTIVOS_DESCARTE = ("no_value", "duplicate", "too_costly", "other")
_COD_VALOR = ("low", "medium", "high", "very_high")
_COD_URGENCIA = ("can_wait", "decays", "fixed_date", "now")


def _id(tipo: int, numero: int) -> str:
    """Um identificador fixo, com cara de UUID (o PostgreSQL guarda ``uuid``)."""
    return f"00000000-0000-7000-8{tipo:03x}-{numero:012x}"


def _iso(momento: datetime) -> str:
    return momento.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Cartao:
    """Um cartão e a sua história, antes de ir para o banco."""

    numero: int
    chave: str
    criado: datetime
    passos: list[tuple[str, datetime, str | None]]  # (coluna, instante, categoria de retrabalho)
    aberto: datetime | None = None
    service_class: str = "standard"
    demand_type: str = "value"
    value_area: str = "feature"
    size: str | None = None
    due_date: str | None = None
    projeto: str | None = None
    cod_value: str | None = None
    cod_urgency: str | None = None
    cod_weekly: float | None = None
    exit_kind: str | None = None
    exit_reason: str | None = None
    exited_at: datetime | None = None
    bloqueios: list[tuple[str, str, datetime, datetime | None]] = field(default_factory=list)
    corrigido: bool = False

    @property
    def comprometido(self) -> datetime | None:
        return next((m for c, m, _ in self.passos if c == "pronto"), None)

    @property
    def entregue(self) -> datetime | None:
        coluna, momento, _ = self.passos[-1]
        return momento if coluna == "entregue" else None


@dataclass
class Quadro:
    """O que o teste precisa saber de um quadro montado."""

    id: str
    nome: str
    numero: int
    colunas: dict[str, str]  # chave -> id
    cartoes: list[Cartao]
    linha: dict[str, Any] = field(default_factory=dict)

    def cartao(self, chave: str) -> Cartao:
        return next(c for c in self.cartoes if c.chave == chave)

    def id_do_cartao(self, chave: str) -> str:
        return _id(0x300 + self.numero, self.cartao(chave).numero)


# ---------------------------------------------------------------------------
# o gerador
# ---------------------------------------------------------------------------


def _escolher(sorteio: float, pesos: tuple[tuple[str, float], ...]) -> str:
    acumulado = 0.0
    for valor, peso in pesos:
        acumulado += peso
        if sorteio < acumulado:
            return valor
    return pesos[-1][0]


def _gerar(semanas: int, escala: int, prefixo: str, inicio: datetime) -> list[Cartao]:
    r = random.Random(SEMENTE_DADOS).random
    cartoes: list[Cartao] = []

    def dias(lo: float, hi: float, fator: float = 1.0) -> timedelta:
        return timedelta(seconds=int((lo + (hi - lo) * r()) * fator * 86400) + 1)

    lentas = max(0, semanas - 5)
    for semana in range(semanas):
        lento = semana >= lentas
        chegadas = (9 + int(r() * 4)) if lento else (5 + int(r() * 5))
        for _ in range(chegadas * escala):
            numero = len(cartoes) + 1
            t0 = inicio + timedelta(weeks=semana) + dias(0, 7)
            cartao = Cartao(numero=numero, chave=f"{prefixo}-{numero}", criado=t0, passos=[])
            if r() < 0.2:
                cartao.passos.append(("caixa", t0, None))
                t = t0 + dias(0.2, 2)
                cartao.aberto = t
                cartao.passos.append(("opcoes", t, None))
            else:
                t = t0
                cartao.passos.append(("opcoes", t, None))

            cartao.size = _escolher(
                r(), (("xs", 0.1), ("s", 0.3), ("m", 0.35), ("l", 0.18), ("xl", 0.07))
            )
            cartao.service_class = _escolher(
                r(),
                (("expedite", 0.1), ("fixed_date", 0.1), ("intangible", 0.1), ("standard", 0.7)),
            )
            cartao.demand_type = _escolher(
                r(), (("value", 0.75), ("failure", 0.15), ("maintenance", 0.1))
            )
            cartao.value_area = _escolher(r(), (("feature", 0.6), ("bug", 0.2), ("tech_debt", 0.2)))
            cartao.projeto = _escolher(r(), (("PLT", 0.45), ("REL", 0.35), ("", 0.2))) or None
            if r() < 0.7:
                cartao.cod_value = _COD_VALOR[int(r() * len(_COD_VALOR))]
                cartao.cod_urgency = _COD_URGENCIA[int(r() * len(_COD_URGENCIA))]
            if r() < 0.2:
                cartao.cod_weekly = float(500 + int(r() * 20) * 250)
            fator = _TAMANHO_FATOR[cartao.size] * (2.5 if lento else 1.0)
            rapido = 0.4 if cartao.service_class == "expedite" else 1.0

            t += dias(1, 10)
            cartao.passos.append(("refinando", t, None))
            descarte, aborto, retrabalho, bloqueio = r(), r(), r(), r()
            if descarte < 0.15:
                t += dias(0.5, 3)
                cartao.exit_kind = "discarded"
                cartao.exit_reason = _MOTIVOS_DESCARTE[int(r() * len(_MOTIVOS_DESCARTE))]
                cartao.exited_at = t
                cartoes.append(cartao)
                continue
            t += dias(0.5, 3)
            cartao.passos.append(("pronto", t, None))
            comprometido = t
            if cartao.service_class == "fixed_date":
                prazo = comprometido + dias(5, 25)
                cartao.due_date = prazo.date().isoformat()
            t += dias(0.5, 5, rapido * (2.0 if lento else 1.0))
            cartao.passos.append(("fazendo", t, None))
            t += dias(1, 6, fator * rapido)
            if aborto < 0.05:
                cartao.exit_kind = "aborted"
                cartao.exit_reason = "too_costly"
                cartao.exited_at = t
                cartoes.append(cartao)
                continue
            cartao.passos.append(("revisao", t, None))
            t += dias(0.2, 4, (2.5 if lento else 1.0) * rapido)
            cartao.passos.append(("testando", t, None))
            t += dias(0.5, 3, rapido)
            if retrabalho < 0.1:
                cartao.passos.append(("fazendo", t, "bug"))
                t += dias(0.5, 2, fator * rapido)
                cartao.passos.append(("testando", t, None))
                t += dias(0.3, 1.5, rapido)
            cartao.passos.append(("entregue", t, None))
            if bloqueio < 0.15:
                bloqueado = comprometido + dias(0.2, 2)
                liberado = bloqueado + dias(0.5, 3)
                categoria = _CATEGORIAS_BLOQUEIO[int(r() * len(_CATEGORIAS_BLOQUEIO))]
                cartao.bloqueios.append((categoria, f"Bloqueio {categoria}", bloqueado, liberado))
            cartoes.append(cartao)
    return cartoes


def _cargas(prefixo: str, inicio: int) -> list[Cartao]:
    """As duas cargas em massa do relatório de impacto (EC11).

    * 11 entregas no minuto 15/09/2026 21:30 com segundos de 1 a 11 (minuto "quebrado":
      sai do impacto), a primeira com a linha do tempo corrigida (volta a contar);
    * 10 entregas às 13:00:00 de 06/10/2026 (minuto redondo: fica).
    """
    out: list[Cartao] = []
    for i in range(11):
        criado = datetime(2026, 9, 1, 12, 0, 0, tzinfo=UTC) + timedelta(hours=i)
        cartao = Cartao(
            numero=inicio + i,
            chave=f"{prefixo}-{inicio + i}",
            criado=criado,
            passos=[
                ("opcoes", criado, None),
                ("pronto", criado + timedelta(days=2, minutes=i), None),
                ("fazendo", criado + timedelta(days=3), None),
                ("entregue", datetime(2026, 9, 15, 21, 30, i + 1, tzinfo=UTC), None),
            ],
            size="s",
            corrigido=(i == 0),
        )
        out.append(cartao)
    for i in range(10):
        criado = datetime(2026, 9, 20, 12, 0, 0, tzinfo=UTC) + timedelta(hours=3 * i)
        cartao = Cartao(
            numero=inicio + 11 + i,
            chave=f"{prefixo}-{inicio + 11 + i}",
            criado=criado,
            passos=[
                ("opcoes", criado, None),
                ("pronto", criado + timedelta(days=1), None),
                ("testando", criado + timedelta(days=4), None),
                ("entregue", datetime(2026, 10, 6, 13, 0, 0, tzinfo=UTC), None),
            ],
            size="m",
        )
        out.append(cartao)
    return out


def _baixa(prefixo: str) -> list[Cartao]:
    """Amostra baixa: duas entregas com uma semana vazia no meio, uma em curso, uma opção."""

    def d(texto: str) -> datetime:
        return datetime.fromisoformat(texto.replace("Z", "+00:00"))

    return [
        Cartao(
            1,
            f"{prefixo}-1",
            d("2026-11-02T13:00:00Z"),
            [
                ("opcoes", d("2026-11-02T13:00:00Z"), None),
                ("pronto", d("2026-11-03T13:00:00Z"), None),
                ("fazendo", d("2026-11-03T18:00:00Z"), None),
                ("entregue", d("2026-11-05T19:30:00Z"), None),
            ],
            size="m",
        ),
        Cartao(
            2,
            f"{prefixo}-2",
            d("2026-11-04T12:00:00Z"),
            [
                ("opcoes", d("2026-11-04T12:00:00Z"), None),
                ("pronto", d("2026-11-05T12:00:00Z"), None),
                ("fazendo", d("2026-11-09T12:00:00Z"), None),
                ("revisao", d("2026-11-12T12:00:00Z"), None),
                ("entregue", d("2026-11-19T20:00:00Z"), None),
            ],
            size="l",
            demand_type="failure",
        ),
        Cartao(
            3,
            f"{prefixo}-3",
            d("2026-11-20T12:00:00Z"),
            [
                ("opcoes", d("2026-11-20T12:00:00Z"), None),
                ("pronto", d("2026-11-24T12:00:00Z"), None),
                ("fazendo", d("2026-11-25T12:00:00Z"), None),
            ],
            size="s",
            bloqueios=[("dependency", "Esperando o fornecedor", d("2026-11-26T12:00:00Z"), None)],
        ),
        Cartao(
            4,
            f"{prefixo}-4",
            d("2026-11-20T15:00:00Z"),
            [("opcoes", d("2026-11-20T15:00:00Z"), None)],
            size="m",
            cod_value="high",
            cod_urgency="decays",
        ),
    ]


def _ate_agora(cartao: Cartao, agora: datetime) -> Cartao:
    """Corta a história no relógio: o que viria depois de ``agora`` não aconteceu ainda."""
    cartao.passos = [p for p in cartao.passos if p[1] <= agora]
    if cartao.exited_at is not None and cartao.exited_at > agora:
        cartao.exit_kind = cartao.exit_reason = cartao.exited_at = None
    bloqueios = []
    for categoria, motivo, inicio, fim in cartao.bloqueios:
        if inicio > agora:
            continue
        entregue = cartao.entregue
        if fim is not None and entregue is not None:
            fim = min(fim, entregue)
        if fim is not None and fim > agora:
            fim = None
        bloqueios.append((categoria, motivo, inicio, fim))
    cartao.bloqueios = bloqueios
    return cartao


# ---------------------------------------------------------------------------
# o banco
# ---------------------------------------------------------------------------


def _inserir_quadro(db: Any, numero: int, nome: str, *, sle_days: int | None) -> Quadro:
    quadro_id = _id(0x100, numero)
    db.ex(
        "INSERT INTO boards (id, product_id, name, slug, description, kind, source_board_id, "
        "count_envelope_in_metrics, confirm_moves, wip_min, wip_max, sle_days, "
        "sle_percentile, created_at, archived) VALUES (?,?,?,?,?,?,NULL,?,?,?,?,?,?,?,FALSE)",
        quadro_id,
        PRODUTO,
        nome,
        f"referencia-{numero}",
        "Quadro de referência do motor de fluxo (KAWA-101)",
        "operational",
        0,
        0,
        None,
        None,
        sle_days,
        85,
        "2026-01-01T00:00:00Z",
    )
    colunas: dict[str, str] = {}
    for chave, nome_coluna, segmento, tipo, posicao, compromisso, entrega in COLUNAS:
        coluna_id = _id(0x200 + numero, posicao + 1)
        db.ex(
            "INSERT INTO columns (id, board_id, group_id, name, position, segment, kind, "
            "wip_min, wip_max, is_commitment_point, is_delivery_point, color, description) "
            "VALUES (?,?,NULL,?,?,?,?,NULL,?,?,?,NULL,NULL)",
            coluna_id,
            quadro_id,
            nome_coluna,
            posicao,
            segmento,
            tipo,
            3 if chave in {"fazendo", "testando"} else None,
            1 if compromisso else 0,
            1 if entrega else 0,
        )
        colunas[chave] = coluna_id
    linha = db.q1("SELECT * FROM boards WHERE id = ?", quadro_id)
    assert linha is not None
    for campo in ("count_envelope_in_metrics", "confirm_moves", "archived"):
        linha[campo] = bool(linha[campo])
    return Quadro(id=quadro_id, nome=nome, numero=numero, colunas=colunas, cartoes=[], linha=linha)


def _inserir_cartao(db: Any, quadro: Quadro, cartao: Cartao) -> None:
    numero_quadro = quadro.numero
    cartao_id = _id(0x300 + numero_quadro, cartao.numero)
    coluna_atual = cartao.passos[-1][0]
    entregue = cartao.entregue
    aberto_bloqueado = any(fim is None for *_, fim in cartao.bloqueios) and entregue is None
    selado = coluna_atual == "caixa"
    db.ex(
        "INSERT INTO cards (id, product_id, board_id, column_id, project_id, key, title, "
        "description, service_class, assignee_id, requester, size, value_area, demand_type, "
        "due_date, position, envelope_state, is_blocked, tags, custom_fields, created_at, "
        "opened_at, committed_at, delivered_at, archived, created_by, cod_value, cod_urgency, "
        "cod_weekly, exit_kind, exit_reason, exited_at) "
        "VALUES (?,?,?,?,?,?,?,NULL,?,NULL,NULL,?,?,?,?,?,?,?,'[]','{}',"
        "?,?,?,?,?,NULL,?,?,?,?,?,?)",
        cartao_id,
        PRODUTO,
        quadro.id,
        quadro.colunas[coluna_atual],
        _id(0x400, 1 if cartao.projeto == "PLT" else 2) if cartao.projeto else None,
        cartao.chave,
        f"Cartão {cartao.chave}",
        cartao.service_class,
        cartao.size,
        cartao.value_area,
        cartao.demand_type,
        f"{cartao.due_date}T00:00:00Z" if cartao.due_date else None,
        cartao.numero,
        "sealed" if selado else "opened",
        1 if aberto_bloqueado else 0,
        _iso(cartao.criado),
        _iso(cartao.aberto) if cartao.aberto else None,
        _iso(cartao.comprometido) if cartao.comprometido else None,
        _iso(entregue) if entregue else None,
        1 if cartao.exit_kind else 0,
        cartao.cod_value,
        cartao.cod_urgency,
        cartao.cod_weekly,
        cartao.exit_kind,
        cartao.exit_reason,
        _iso(cartao.exited_at) if cartao.exited_at else None,
    )
    anterior: tuple[str, datetime] | None = None
    posicao = {chave: pos for chave, _, _, _, pos, _, _ in COLUNAS}
    for indice, (coluna, momento, retrabalho) in enumerate(cartao.passos):
        db.ex(
            "INSERT INTO card_movements (id, card_id, board_id, from_column_id, to_column_id, "
            "from_segment, to_segment, moved_at, moved_by, seconds_in_from_column, note, "
            "is_backward, source, rework_category, rework_reason) "
            "VALUES (?,?,?,?,?,?,?,?,NULL,?,NULL,?,'seed',?,?)",
            _id(0x500 + numero_quadro, cartao.numero * 16 + indice),
            cartao_id,
            quadro.id,
            quadro.colunas[anterior[0]] if anterior else None,
            quadro.colunas[coluna],
            _SEGMENTO[anterior[0]] if anterior else None,
            _SEGMENTO[coluna],
            _iso(momento),
            int((momento - anterior[1]).total_seconds()) if anterior else None,
            1 if anterior and posicao[coluna] < posicao[anterior[0]] else 0,
            retrabalho,
            "Voltou do teste" if retrabalho else None,
        )
        anterior = (coluna, momento)
    for indice, (categoria, motivo, inicio, fim) in enumerate(cartao.bloqueios):
        db.ex(
            "INSERT INTO blockers (id, card_id, reason, category, started_at, ended_at, "
            "created_by) VALUES (?,?,?,?,?,?,NULL)",
            _id(0x600 + numero_quadro, cartao.numero * 4 + indice),
            cartao_id,
            motivo,
            categoria,
            _iso(inicio),
            _iso(fim) if fim else None,
        )
    if cartao.corrigido:
        db.ex(
            "INSERT INTO card_events (id, card_id, board_id, actor_id, event_type, field, "
            "old_value, new_value, created_at) "
            "VALUES (?,?,?,NULL,'updated','timeline',NULL,NULL,?)",
            _id(0x700 + numero_quadro, cartao.numero),
            cartao_id,
            quadro.id,
            "2026-09-16T12:00:00Z",
        )


def montar(
    db: Any, *, escala: int = 1, semanas: int = SEMANAS, agora: datetime = AGORA
) -> dict[str, Quadro]:
    """Grava o workspace, os projetos e os três quadros; devolve ``{nome: Quadro}``.

    ``escala`` multiplica as chegadas e ``semanas`` estende a história (a medição usa as
    duas); o teste de referência usa os valores padrão.
    """
    db.ex(
        "INSERT INTO workspace (id, name, timezone, updated_at) VALUES (?,?,?,?)",
        "workspace",
        "Referência do motor",
        FUSO,
        "2026-01-01T00:00:00Z",
    )
    for numero, (chave, nome) in enumerate((("PLT", "Plataforma"), ("REL", "Relatórios")), 1):
        db.ex(
            "INSERT INTO projects (id, product_id, name, key, color, status, created_at, "
            "archived) VALUES (?,?,?,?,NULL,'active',?,FALSE)",
            _id(0x400, numero),
            PRODUTO,
            nome,
            chave,
            "2026-01-01T00:00:00Z",
        )

    quadros: dict[str, Quadro] = {}
    # a medição estende a história para trás, terminando no mesmo relógio
    inicio = INICIO if semanas == SEMANAS else INICIO - timedelta(weeks=semanas - SEMANAS)

    referencia = _inserir_quadro(db, 1, "Fluxo de referência", sle_days=21)
    cartoes = _gerar(semanas, escala, "REF", inicio)
    cartoes += _cargas("REF", len(cartoes) + 1)
    referencia.cartoes = [_ate_agora(c, agora) for c in cartoes]
    quadros["referencia"] = referencia

    baixa = _inserir_quadro(db, 2, "Amostra baixa", sle_days=None)
    baixa.cartoes = [_ate_agora(c, agora) for c in _baixa("BAI")]
    quadros["baixa"] = baixa

    quadros["vazio"] = _inserir_quadro(db, 3, "Quadro vazio", sle_days=7)

    for quadro in quadros.values():
        for cartao in quadro.cartoes:
            if cartao.passos:
                _inserir_cartao(db, quadro, cartao)
    return quadros
