"""Human-readable texts in the caller's language (product decision of 17/10/2026).

The flow engine (metrics, KMM, Monte Carlo, simulator) writes sentences for
people: labels, verdicts, interpretations, next actions. They come back in the
language of whoever is calling — Brazilian Portuguese (``pt-BR``) or English
(``en``) — while the source code stays readable English, gettext style::

    _("Observed WIP is {ratio}× throughput", ratio=num(ratio, 1))

* English is the default and the catalog key. ``_`` returns the English string
  untouched (formatted with ``values`` when given), so English output is exactly
  what the code produced before translation existed.
* :data:`PT` maps every English source string to its pt-BR translation, with the
  very same ``{placeholders}``. A missing entry falls back to English;
  ``tests/test_textos.py`` checks statically that none is missing or unused.
* :func:`N_` marks a string for the catalog without translating it, for tables
  built at import time (translate at use time with ``_(value)``).
* :func:`num` and :func:`date_label` format numbers and dates for the locale.

Machine keys, codes, enum values, ids and error-envelope messages are never
translated: the UI translates errors by their code.

The locale lives in a context variable set once per request by
:func:`backend.app.deps.get_current_user` (like the product in :mod:`.tenancy`);
requests without a user read English.
"""

from __future__ import annotations

import re
from contextvars import ContextVar, Token
from datetime import date

__all__ = [
    "EN",
    "N_",
    "PT",
    "PT_BR",
    "_",
    "_n",
    "current_locale",
    "date_label",
    "default_locale",
    "delta_pct",
    "effective_locale",
    "locale",
    "num",
    "on_platform",
    "set_locale",
    "set_via",
]

EN = "en"
PT_BR = "pt-BR"
SUPPORTED_LOCALES: tuple[str, ...] = (PT_BR, EN)

#: The effective locale of the current request.
current_locale: ContextVar[str] = ContextVar("nagare_locale", default=EN)
#: Where the current request came from: ``pampufa`` (the platform) or ``local``.
current_via: ContextVar[str] = ContextVar("nagare_via", default="local")


def default_locale(via: str | None) -> str:
    """Portuguese through the Pampufa, English on the Nagare's own login (N2)."""
    return PT_BR if via == "pampufa" else EN


def effective_locale(chosen: str | None, via: str | None) -> str:
    """The user's own choice when it is a supported one, else the default for ``via``.

    Through the Pampufa it is always Portuguese, like the rest of the platform (SR GJ 4.7,
    04/11/2026): the choice is kept and only applies to the standalone Nagare."""
    if via == "pampufa":
        return PT_BR
    return chosen if chosen in SUPPORTED_LOCALES else default_locale(via)


def set_locale(value: str | None) -> Token[str]:
    """Fix the locale for the rest of the request (unknown values mean English)."""
    return current_locale.set(value if value in SUPPORTED_LOCALES else EN)


def locale() -> str:
    """The locale of the current request."""
    return current_locale.get()


def set_via(value: str | None) -> Token[str]:
    """Remember whether this request came through the Pampufa platform."""
    return current_via.set("pampufa" if value == "pampufa" else "local")


def on_platform() -> bool:
    """True inside the Pampufa, where the Nagare-only screens (simulator) do not exist."""
    return current_via.get() == "pampufa"


# ---------------------------------------------------------------------------
# translation
# ---------------------------------------------------------------------------


def _(english: str, /, **values: object) -> str:
    """``english`` in the current locale, then ``.format(**values)`` when given."""
    text = PT.get(english, english) if current_locale.get() == PT_BR else english
    return text.format(**values) if values else text


def N_(english: str, /) -> str:
    """Mark ``english`` for the catalog and return it untranslated."""
    return english


def _n(singular: str, plural: str, count: float, /) -> str:
    """``singular`` when ``count`` is one, else ``plural`` — then translated."""
    return _(singular if abs(float(count) - 1) < 1e-9 else plural)


# ---------------------------------------------------------------------------
# numbers and dates
# ---------------------------------------------------------------------------

_NUMBER = re.compile(r"^([+-]?)(\d+)(?:\.(\d+))?([^\d.]*)$")


def num(value: object, places: int | str | None = None) -> str:
    """A number for a sentence: ``","`` decimals and ``"."`` thousands in pt-BR.

    ``places`` picks the English formatting the code always used: ``None`` is
    ``str(value)``, an ``int`` is ``f"{value:.{places}f}"`` and a string is a
    format spec (``"+.1f"``, ``"g"``). English output is exactly that string.
    """
    if places is None:
        text = str(value)
    elif isinstance(places, int):
        text = f"{value:.{places}f}"
    else:
        text = format(value, places)
    if current_locale.get() != PT_BR:
        return text
    match = _NUMBER.match(text)
    if match is None:
        return text
    sign, whole, fraction, rest = match.groups()
    grouped = f"{int(whole):,}".replace(",", ".")
    return sign + grouped + ("," + fraction if fraction is not None else "") + rest


def delta_pct(value: float | None) -> str:
    """`` (+4.2%)`` after a figure, or nothing when the change is undefined."""
    return "" if value is None else f" ({num(value, '+.1f')}%)"


_MONTHS_EN: tuple[str, ...] = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)
_MONTHS_PT: tuple[str, ...] = (
    "janeiro",
    "fevereiro",
    "março",
    "abril",
    "maio",
    "junho",
    "julho",
    "agosto",
    "setembro",
    "outubro",
    "novembro",
    "dezembro",
)


def date_label(value: date, reference: date | None = None) -> str:
    """``12 Oct`` / ``12 de outubro`` — the year only when it is not ``reference``'s.

    Hand-rolled rather than ``strftime``: ``%-d`` is not portable and ``%b``
    depends on the process locale, and a forecast must read the same everywhere.
    """
    with_year = reference is None or value.year != reference.year
    if current_locale.get() == PT_BR:
        day = "1º" if value.day == 1 else str(value.day)
        label = f"{day} de {_MONTHS_PT[value.month - 1]}"
        return f"{label} de {value.year}" if with_year else label
    label = f"{value.day} {_MONTHS_EN[value.month - 1]}"
    return f"{label} {value.year}" if with_year else label


# ---------------------------------------------------------------------------
# the pt-BR catalog — English source string -> translation, same placeholders
# ---------------------------------------------------------------------------

PT: dict[str, str] = {
    # NGK-206 (RI1–RI8): REP-19, o relatório de impacto em Reports
    "{names} and {more} more": "{names} e mais {more}",
    "Queue": "Espera",
    "Envelope": "Envelope",
    "Every delivery in the period has trustworthy dates ({total}).": (
        "Todas as entregas do período têm datas confiáveis ({total})."
    ),
    "Activity": "Toque",
    "In short": "Em resumo",
    (
        "Only deliveries with trustworthy dates count. The SLE counts from the commitment, "
        "like the SLE warning."
    ): (
        "Só contam as entregas com datas confiáveis. O SLE conta desde o compromisso, como "
        "o aviso do SLE."
    ),
    "Before and after the change": "Antes e depois da mudança",
    "Throughput of the counted deliveries before and after the change date.": (
        "A vazão das entregas contadas antes e depois da data da mudança."
    ),
    "How long it takes": "Quanto tempo leva",
    (
        "The system lead time runs from the commitment to the delivery; the customer's, "
        "from the card's creation."
    ): "O lead time do sistema vai do compromisso à entrega; o do cliente, da criação do cartão.",
    (
        "Mean time the counted deliveries spent in each column before leaving the board, "
        "and its share of the whole time."
    ): (
        "O tempo médio que as entregas contadas passaram em cada coluna antes de sair do "
        "quadro, e a parte de cada uma no tempo todo."
    ),
    "By board": "Por quadro",
    "Age of the work in progress": "Idade do trabalho em andamento",
    "The cards committed and not yet delivered at the end of the period, by age.": (
        "Os cartões comprometidos e ainda não entregues no fim do período, pela idade."
    ),
    "The load filter is off: every delivery in the period counts.": (
        "O filtro de lote está desligado: toda entrega do período conta."
    ),
    (
        "A delivery is left out when its commitment or its delivery fell in a minute with "
        "{n} or more movements on the board: a load, whose dates say when it ran, not when "
        "the work happened. Minutes where every movement has zero seconds (dates written by "
        "hand) and cards corrected through the real-dates route still count. Change the "
        "limit under “Advanced”."
    ): (
        "Fica de fora a entrega cujo compromisso ou entrega caiu num minuto com {n} ou mais "
        "movimentos no quadro: um lote, cujas datas dizem quando ele rodou, não quando o "
        "trabalho aconteceu. Continuam contando os minutos em que todos os movimentos têm "
        "os segundos zerados (datas escritas à mão) e os cartões corrigidos pela rota de "
        "datas reais. O limite muda em “Avançado”."
    ),
    "What was left out": "O que ficou de fora",
    "Impact report": "Relatório de impacto",
    (
        "The numbers of a case study for one or more boards: SLE met, lead time, where the "
        "work waits, throughput before and after a change, the age of the work in progress "
        "and the failure demand, only from deliveries with trustworthy dates."
    ): (
        "Os números de um estudo de caso para um ou mais quadros: SLE cumprido, lead time, "
        "onde o trabalho espera, vazão antes e depois de uma mudança, idade do trabalho em "
        "andamento e demanda de falha, só com as entregas de datas confiáveis."
    ),
    "Deliveries counted": "Entregas contadas",
    "SLE met": "SLE cumprido",
    "System lead time (P85)": "Lead time do sistema (P85)",
    "Customer lead time (P85)": "Lead time do cliente (P85)",
    "Deliveries": "Entregas",
    "P50": "P50",
    "P85": "P85",
    "Mean": "Média",
    "Oldest": "Mais velho",
    "Age (P50)": "Idade (P50)",
    "Age (P85)": "Idade (P85)",
    "Above the SLE": "Acima do SLE",
    (
        "{counted} of {total} deliveries in the period; {left_out} left out because their "
        "dates came from a load."
    ): (
        "{counted} de {total} entregas do período; {left_out} ficaram de fora porque as "
        "datas vieram de um lote."
    ),
    "{within} of {of} deliveries within the board's SLE, counted from the commitment.": (
        "{within} de {of} entregas dentro do SLE do quadro, contado desde o compromisso."
    ),
    "From the commitment to the delivery: 85% of the deliveries took this or less.": (
        "Do compromisso à entrega: 85% das entregas levaram isto ou menos."
    ),
    "Throughput after the change": "Vazão depois da mudança",
    "At the end of the period: {over} above the SLE; the oldest is {days} days old.": (
        "No fim do período: {over} acima do SLE; o mais velho tem {days} dias."
    ),
    "{failure} of {of} deliveries fixed something that failed.": (
        "{failure} de {of} entregas consertaram algo que falhou."
    ),
    (
        "{left_out} of {total} deliveries were left out because their dates came from a "
        "load: see “What was left out”."
    ): (
        "{left_out} de {total} entregas ficaram de fora porque as datas vieram de um lote: "
        "veja “O que ficou de fora”."
    ),
    "No delivery with trustworthy dates in this period.": (
        "Nenhuma entrega com datas confiáveis neste período."
    ),
    "All boards": "Todos os quadros",
    "Kept in: {corrected} cards with corrected dates and {kept} minutes written by hand.": (
        "Continuaram contando: {corrected} cartões com datas corrigidas e {kept} minutos "
        "escritos à mão."
    ),
    "Nothing was left out: no load in this period.": (
        "Nada ficou de fora: nenhum lote neste período."
    ),
    "Deliveries per week after the change date, against before it.": (
        "Entregas por semana depois da data da mudança, contra antes dela."
    ),
    "Deliveries counted per week in the period.": "Entregas contadas por semana no período.",
    "Deliveries per week": "Entregas por semana",
    "Minute": "Minuto",
    "Movements": "Movimentos",
    "Deliveries left out": "Entregas de fora",
    "Before the change": "Antes da mudança",
    "After the change": "Depois da mudança",
    "{n} in {days} days": "{n} em {days} dias",
    "Delivered before": "Entregues antes",
    "Per week before": "Por semana antes",
    "Delivered after": "Entregues depois",
    "Per week after": "Por semana depois",
    "Mean time per column": "Tempo médio por coluna",
    "Share of the time": "Parte do tempo",
    "Mean time": "Tempo médio",
    "Left out": "De fora",
    "SLE (days)": "SLE (dias)",
    "commitment point": "ponto de compromisso",
    # NGK-151 (SP3): a saúde da previsão do projeto entrou no vermelho
    "{key}: the forecast turned red ({chance}% by {date})": (
        "{key}: a previsão ficou vermelha ({chance}% até {date})"
    ),
    "{name} — {open} open cards; 85% likely by {p85}.": (
        "{name} — {open} cartões abertos; 85% de chance até {p85}."
    ),
    # NGK-159 (PE1–PE5): políticas explícitas por coluna
    "Request understood: who asked and why": "Pedido entendido: quem pediu e por quê",
    "Priority discussed": "Prioridade conversada",
    "Open questions answered": "Perguntas respondidas",
    "Scope and acceptance on the card": "Escopo e aceite no cartão",
    "Size estimated": "Tamanho estimado",
    "Priority confirmed": "Prioridade confirmada",
    "Nothing prevents starting": "Nada impede começar",
    "Acceptance criteria met": "Critérios de aceite atendidos",
    "Tests passing": "Testes passando",
    "Code reviewed": "Código revisado",
    "Released to the test environment": "Publicado na homologação",
    "Test script in a comment": "Roteiro de teste no comentário",
    "The requester tested and accepted": "Quem pediu testou e aceitou",
    "Released to production": "Publicado na produção",
    "Left a column without its policy": "Saídas sem a política da coluna",
    "Out of the column": "Saiu da coluna",
    "Exit criteria not ticked": "Critérios de saída não marcados",
    "No card left a column without its exit criteria in this period.": (
        "Nenhum cartão saiu de uma coluna sem os critérios de saída neste período."
    ),
    (
        "Moves out of a column with explicit policies that left some exit criteria "
        "unticked. They are never refused: this list is what to talk about."
    ): (
        "Movimentos para fora de uma coluna com política explícita que deixaram critérios de "
        "saída sem marcar. Nunca são recusados: esta lista é o que conversar."
    ),
    # NGK-150 (UP1–UP9): custo do atraso, triagem e descarte com motivo
    "Upstream discard rate": "Taxa de descarte no upstream",
    (
        "Discarding options deliberately, with a reason, is what Anderson's KMM asks of upstream "
        "Kanban: a team that commits to everything that arrives is not choosing. The discard rate "
        "shows the options left behind on purpose."
    ): (
        "Descartar opções de propósito, com motivo, é o que o KMM de Anderson pede do Kanban de "
        "upstream: o time que se compromete com tudo o que chega não está escolhendo. A taxa de "
        "descarte mostra as opções deixadas de lado de propósito."
    ),
    (
        "Decide at least {n} upstream options in the window — commit them or discard them with a "
        "reason — so the discard rate has a sample."
    ): (
        "Decida pelo menos {n} opções do upstream no período — comprometa ou descarte com motivo — "
        "para a taxa de descarte ter amostra."
    ),
    "Not enough value": "Sem valor suficiente",
    "Duplicate": "Duplicada",
    "Solved another way": "Resolvida de outro jeito",
    "Not needed anymore": "Não é mais necessária",
    "Opened by mistake": "Aberta por engano",
    "The client gave up": "Cliente desistiu",
    "Costs too much": "Custo alto demais",
    "Missed the window": "Prazo perdido",
    "Discarded": "Descartado",
    "Aborted": "Abortado",
    "Upstream: triage and discard": "Upstream: triagem e descarte",
    (
        "The discard rate upstream and the abort rate after the commitment point, with the reasons "
        "and the cards that left, and the upstream options ranked by CD3."
    ): (
        "A taxa de descarte no upstream e a de aborto depois do compromisso, com os motivos e os "
        "cartões que saíram, e as opções do upstream em ordem de CD3."
    ),
    "Discard and abort": "Descarte e aborto",
    (
        "Discarding upstream is a good, cheap decision; aborting after the commitment point is the "
        "expensive one."
    ): ("Descartar no upstream é decisão boa e barata; abortar depois do compromisso é a cara."),
    "Reasons": "Motivos",
    "Cards that left the board": "Cartões que saíram do quadro",
    "Triage of the upstream today": "Triagem do upstream hoje",
    (
        "CD3 is the cost of delay per week divided by the duration in weeks; the duration is the "
        "board's median lead time for the card's size."
    ): (
        "O CD3 é o custo do atraso por semana dividido pela duração em semanas; a duração é a "
        "mediana do lead time do quadro para o tamanho do cartão."
    ),
    "Discard rate (upstream)": "Taxa de descarte (upstream)",
    "Abort rate (after commitment)": "Taxa de aborto (depois do compromisso)",
    "Committed": "Comprometidos",
    "Few options were decided in the period: read the discard rate as a hint, not a trend.": (
        "Poucas opções foram decididas no período: leia a taxa de descarte como indício, não como "
        "tendência."
    ),
    "Discarded ÷ (discarded + committed) in the period.": (
        "Descartados ÷ (descartados + comprometidos) no período."
    ),
    "Aborted ÷ (aborted + delivered) in the period.": (
        "Abortados ÷ (abortados + entregues) no período."
    ),
    "No card left the board with a reason in this period.": (
        "Nenhum cartão saiu do quadro com motivo neste período."
    ),
    "No open option upstream.": "Nenhuma opção aberta no upstream.",
    "Exit": "Saída",
    "Note": "Observação",
    "Rank": "Posição",
    "Duration": "Duração",
    "CD3": "CD3",
    "Cost of delay per week (money)": "Custo do atraso por semana (R$)",
    "Cost of delay per week (points)": "Custo do atraso por semana (pontos)",
    # -- flow/metrics.py -------------------------------------------------------
    "Expedite": "Urgente",
    "Standard": "Padrão",
    "Fixed date": "Data fixa",
    "Intangible": "Intangível",
    "Value demand": "Demanda de valor",
    "Failure demand": "Demanda de falha",
    "Maintenance": "Manutenção",
    "Feature": "Funcionalidade",
    "Defect": "Defeito",
    "Risk": "Risco",
    "Debt": "Dívida técnica",
    "Compliance": "Conformidade",
    "Unknown": "Desconhecido",
    "Dependency": "Dependência",
    "External Vendor": "Fornecedor externo",
    "Waiting On Customer": "Aguardando o cliente",
    "Technical": "Técnico",
    "People": "Pessoas",
    "Environment": "Ambiente",
    "Other": "Outro",
    "Day": "Dia",
    "Week": "Semana",
    "Month": "Mês",
    "Delivered per day": "Entregues por dia",
    "Delivered per week": "Entregues por semana",
    "Delivered per month": "Entregues por mês",
    "{n}-day rolling average": "Média móvel de {n} dias",
    "{n}-week rolling average": "Média móvel de {n} semanas",
    "{n}-month rolling average": "Média móvel de {n} meses",
    "{p}th percentile — {value}d": "Percentil {p} — {value} d",
    "Erratic — investigate batching, blockers and unplanned work before forecasting.": (
        "Errática — investigue lotes, bloqueios e trabalho não planejado antes de fazer previsões."
    ),
    "Queue-dominated: over 85% of lead time is waiting. Attack the biggest queue first.": (
        "Dominada por filas: mais de 85% do lead time é espera. Ataque primeiro a maior fila."
    ),
    (
        "Long tail: the slowest 5% take several times the median. Look for blocked or oversized "
        "items."
    ): (
        "Cauda longa: os 5% mais lentos levam várias vezes a mediana. Procure itens bloqueados "
        "ou grandes demais."
    ),
    "{verdict} Arrivals and departures are balanced.": (
        "{verdict} Chegadas e saídas estão equilibradas."
    ),
    "Customer lead time": "Lead time do cliente",
    "System lead time": "Lead time do sistema",
    "Discovery lead time": "Lead time de descoberta",
    "Not enough periods to judge variability.": (
        "Períodos insuficientes para avaliar a variabilidade."
    ),
    "Highly predictable — forecasts from this history will be tight.": (
        "Altamente previsível — as previsões a partir deste histórico serão precisas."
    ),
    "Normal variability — probabilistic forecasting works well here.": (
        "Variabilidade normal — a previsão probabilística funciona bem aqui."
    ),
    "Lumpy delivery — expect wide forecast ranges until batch sizes drop.": (
        "Entrega irregular — espere faixas de previsão largas até os lotes diminuírem."
    ),
    "No delivered work in this window, so there is no efficiency to report.": (
        "Nenhum trabalho entregue nesta janela, então não há eficiência a relatar."
    ),
    "Excellent — very little of the lead time is spent waiting.": (
        "Excelente — muito pouco do lead time é gasto em espera."
    ),
    "Healthy for knowledge work; most teams sit below this.": (
        "Saudável para trabalho do conhecimento; a maioria dos times fica abaixo disso."
    ),
    "Typical. The lever is queue removal, not working faster.": (
        "Típica. A alavanca é eliminar filas, não trabalhar mais rápido."
    ),
    "Not enough delivered work to describe the shape of the distribution.": (
        "Trabalho entregue insuficiente para descrever a forma da distribuição."
    ),
    "Tight distribution — the process behaves consistently across item types.": (
        "Distribuição concentrada — o processo se comporta de forma consistente entre os tipos "
        "de item."
    ),
    "Typical right-skewed Kanban distribution. Forecast with percentiles, not averages.": (
        "Distribuição Kanban típica, assimétrica à direita. Faça previsões com percentis, não "
        "com médias."
    ),
    "Nothing was delivered in this window, so Little's Law cannot be evaluated.": (
        "Nada foi entregue nesta janela, então a Lei de Little não pode ser avaliada."
    ),
    "Too few deliveries in this window to check Little's Law.": (
        "Poucas entregas nesta janela para conferir a Lei de Little."
    ),
    "Not enough committed work in flight to compare observed and predicted WIP.": (
        "Trabalho comprometido em andamento insuficiente para comparar o WIP observado com o "
        "previsto."
    ),
    "The system is behaving as a stable queue: observed WIP matches throughput × cycle time.": (
        "O sistema se comporta como uma fila estável: o WIP observado corresponde a vazão × "
        "tempo de ciclo."
    ),
    "{verdict} Arrivals are outpacing departures; the queue is still growing.": (
        "{verdict} As chegadas superam as saídas; a fila continua crescendo."
    ),
    "{verdict} Departures outpaced arrivals; the team is draining an existing queue.": (
        "{verdict} As saídas superaram as chegadas; o time está esvaziando uma fila existente."
    ),
    "Date": "Data",
    "Cards": "Cartões",
    "Delivered": "Entregues",
    "{metric} (days)": "{metric} (dias)",
    "Column": "Coluna",
    "Age (days)": "Idade (dias)",
    "Touch time": "Tempo de trabalho",
    "Wait time": "Tempo de espera",
    "Average days per card by column": "Média de dias por cartão em cada coluna",
    "Days": "Dias",
    "{metric} distribution": "{metric}: distribuição",
    "Items": "Itens",
    "Category": "Categoria",
    "Blocked days": "Dias bloqueados",
    "Class of service (delivered)": "Classe de serviço (entregues)",
    "Demand type (delivered)": "Tipo de demanda (entregues)",
    "Delivered by project": "Entregues por projeto",
    "Class": "Classe",
    "Needs delivered work in both classes.": "Precisa de trabalho entregue nas duas classes.",
    (
        "Expedite work clears far faster than standard work; the standard class is absorbing "
        "the interruption cost."
    ): (
        "O trabalho urgente sai muito mais rápido que o padrão; a classe padrão está absorvendo "
        "o custo das interrupções."
    ),
    (
        "Expedite and standard classes finish at comparable speed — the expedite lane is not "
        "distorting the flow."
    ): (
        "As classes urgente e padrão terminam em velocidade comparável — a raia de urgentes não "
        "está distorcendo o fluxo."
    ),
    "Work in progress": "Trabalho em andamento",
    "WIP": "WIP",
    (
        "Observed WIP is well above throughput × cycle time — work is entering faster than it "
        "leaves, so lead times will keep growing."
    ): (
        "O WIP observado está bem acima de vazão × tempo de ciclo — o trabalho entra mais "
        "rápido do que sai, então os lead times vão continuar crescendo."
    ),
    (
        "Observed WIP is below throughput × cycle time — the window probably closed on a batch "
        "of deliveries, or items are leaving the board without a delivery movement."
    ): (
        "O WIP observado está abaixo de vazão × tempo de ciclo — a janela provavelmente fechou "
        "logo após um lote de entregas, ou itens estão saindo do quadro sem uma movimentação de "
        "entrega."
    ),
    "Lead time (85th pct)": "Lead time (percentil 85)",
    "85% of delivered work finished within this many days.": (
        "85% do trabalho entregue terminou em até este número de dias."
    ),
    "Mean cycle time from the commitment point to delivery.": (
        "Tempo de ciclo médio do ponto de compromisso até a entrega."
    ),
    "Mean time demand spends upstream before the team commits to it.": (
        "Tempo médio que a demanda passa no upstream antes de o time se comprometer com ela."
    ),
    "Mean time per delivered item spent in activity columns.": (
        "Tempo médio por item entregue nas colunas de atividade."
    ),
    "Mean time per delivered item spent parked in queue columns.": (
        "Tempo médio por item entregue parado nas colunas de fila."
    ),
    "Flow efficiency": "Eficiência de fluxo",
    "Touch time as a share of total lead time. Most teams start near 15%.": (
        "Tempo de trabalho como fração do lead time total. A maioria dos times começa perto de 15%."
    ),
    "Throughput": "Vazão",
    "Delivered items per week across the selected window.": (
        "Itens entregues por semana na janela selecionada."
    ),
    "Items that reached the delivery point inside the window.": (
        "Itens que chegaram ao ponto de entrega dentro da janela."
    ),
    "Arrival rate": "Taxa de chegada",
    "New demand entering the flow per week. Compare with throughput.": (
        "Nova demanda entrando no fluxo por semana. Compare com a vazão."
    ),
    "Net flow": "Fluxo líquido",
    "Arrivals minus departures. Sustained positive net flow grows the queue.": (
        "Chegadas menos saídas. Um fluxo líquido positivo e persistente aumenta a fila."
    ),
    "Committed items not yet delivered, as of the end of the window.": (
        "Itens comprometidos ainda não entregues, no fim da janela."
    ),
    "Average WIP": "WIP médio",
    "Mean daily work in progress across the window.": (
        "Média diária de trabalho em andamento na janela."
    ),
    "Average age": "Idade média",
    "Mean age of items currently in flight, measured from commitment.": (
        "Idade média dos itens em andamento, medida a partir do compromisso."
    ),
    "Oldest item": "Item mais antigo",
    "Age of the longest-running item in flight. The first thing to unblock.": (
        "Idade do item em andamento há mais tempo. A primeira coisa a destravar."
    ),
    "SLE attainment": "Cumprimento do SLE",
    "Due-date performance": "Desempenho de prazo",
    "Fixed-date items delivered on or before their due date.": (
        "Itens de data fixa entregues até a data prevista."
    ),
    "Delivered items that existed only because something else failed.": (
        "Itens entregues que só existiram porque algo falhou."
    ),
    "Lead time blocked": "Lead time bloqueado",
    "Share of delivered items' lead time spent explicitly blocked.": (
        "Fração do lead time dos itens entregues passada explicitamente bloqueada."
    ),
    "Cards blocked": "Cartões bloqueados",
    "Distinct cards that were blocked at some point in the window.": (
        "Cartões distintos que ficaram bloqueados em algum momento da janela."
    ),
    "Throughput variability": "Variabilidade da vazão",
    (
        "Coefficient of variation of weekly throughput. Below 0.5 the flow is predictable "
        "enough to forecast without heroics."
    ): (
        "Coeficiente de variação da vazão semanal. Abaixo de 0,5 o fluxo é previsível o "
        "bastante para prever sem heroísmo."
    ),
    "Little's Law coherence": "Coerência com a Lei de Little",
    (
        "Observed average WIP divided by throughput × cycle time. A value near 1.0 means the "
        "system is stable and the metrics can be trusted."
    ): (
        "WIP médio observado dividido por vazão × tempo de ciclo. Um valor perto de 1,0 "
        "significa que o sistema está estável e as métricas são confiáveis."
    ),
    "SLE — {percentile}% in {days}d": "SLE — {percentile}% em {days} d",
    "In-flight cards": "Cartões em andamento",
    "system lead time of items delivered in this window": (
        "lead time do sistema dos itens entregues nesta janela"
    ),
    "Sealed envelope": "Envelope lacrado",
    "Blocked days by category": "Dias bloqueados por categoria",
    "Cumulative share": "Fração acumulada",
    (
        "Mean elapsed time from the moment demand entered the flow to delivery (sealed-envelope "
        "time counted)."
    ): (
        "Tempo médio decorrido desde a entrada da demanda no fluxo até a entrega (tempo de "
        "envelope lacrado incluído)."
    ),
    "Mean elapsed time from the moment demand entered the flow to delivery.": (
        "Tempo médio decorrido desde a entrada da demanda no fluxo até a entrega."
    ),
    (
        "Share of delivered work inside the {days}-day service level expectation (target "
        "{percentile}%)."
    ): (
        "Fração do trabalho entregue dentro da expectativa de nível de serviço de {days} dias "
        "(meta de {percentile}%)."
    ),
    "No service level expectation is set on this board.": (
        "Este quadro não tem expectativa de nível de serviço (SLE) definida."
    ),
    "{low}–{high}d": "{low}–{high} d",
    "Unassigned": "Sem projeto",
    # -- flow/kmm.py -----------------------------------------------------------
    "Oblivious": "Alheio",
    "No measurement at all — the pre-kanban baseline.": (
        "Nenhuma medição — a linha de base anterior ao kanban."
    ),
    "Emerging": "Emergente",
    "Visualise the work and count what is in progress.": (
        "Visualizar o trabalho e contar o que está em andamento."
    ),
    "Defined": "Definido",
    "Average lead time, throughput, aging and classification.": (
        "Lead time médio, vazão, envelhecimento e classificação."
    ),
    "Managed": "Gerenciado",
    "Distributions, service level expectations, CFD and flow efficiency.": (
        "Distribuições, expectativas de nível de serviço, CFD e eficiência de fluxo."
    ),
    "Quantitatively Managed": "Gerenciado quantitativamente",
    "Probabilistic forecasts, variability, failure demand and flow debt.": (
        "Previsões probabilísticas, variabilidade, demanda de falha e dívida de fluxo."
    ),
    "Optimizing": "Otimizando",
    "End-to-end lead time, bottleneck analysis and controlled experiments.": (
        "Lead time de ponta a ponta, análise de gargalos e experimentos controlados."
    ),
    "Congruent": "Congruente",
    "Portfolio roll-up and alignment between flow and business outcomes.": (
        "Consolidação do portfólio e alinhamento entre fluxo e resultados de negócio."
    ),
    "Board in use": "Quadro em uso",
    (
        "Anderson's first rung asks only that work be pulled onto a visual board at all — "
        "Yoshima calls this simply colocar o trabalho na parede (put the work on the wall), the "
        "precondition every later metric depends on."
    ): (
        "O primeiro degrau de Anderson pede apenas que o trabalho seja levado a um quadro "
        "visual — Yoshima chama isso simplesmente de colocar o trabalho na parede, a "
        "pré-condição de que toda métrica posterior depende."
    ),
    "Put real, current work onto this board — an empty board cannot be measured.": (
        "Coloque trabalho real e atual neste quadro — um quadro vazio não pode ser medido."
    ),
    "WIP count": "Contagem de WIP",
    (
        "Reading the number of items currently in progress is Anderson's ML1 threshold metric — "
        "the first number a team can state without any movement history at all."
    ): (
        "Ler o número de itens em andamento é a métrica de entrada do ML1 de Anderson — o "
        "primeiro número que um time consegue informar sem nenhum histórico de movimentação."
    ),
    (
        "Mark one column as the commitment point and one as the delivery point so "
        "work-in-progress has a clear boundary to be counted against."
    ): (
        "Marque uma coluna como ponto de compromisso e outra como ponto de entrega para que o "
        "trabalho em andamento tenha uma fronteira clara para ser contado."
    ),
    "Cards visualised": "Cartões visualizados",
    (
        "Representing each unit of work as its own card — not a batched checklist — is what "
        "turns a board into a kanban system rather than a generic to-do list, per Anderson's "
        "ML1 definition."
    ): (
        "Representar cada unidade de trabalho como um cartão próprio — e não como um checklist "
        "em lote — é o que transforma um quadro num sistema kanban em vez de uma lista de "
        "tarefas genérica, segundo a definição de ML1 de Anderson."
    ),
    "Add the team's actual work items as individual cards on the board.": (
        "Adicione os itens de trabalho reais do time como cartões individuais no quadro."
    ),
    "Average lead time": "Lead time médio",
    (
        "Computing a mean lead time from real movement timestamps — not a guess — is Anderson's "
        "ML2 threshold: the first quantitative promise a team can make to a customer."
    ): (
        "Calcular um lead time médio a partir dos horários reais de movimentação — e não de um "
        "palpite — é a entrada do ML2 de Anderson: a primeira promessa quantitativa que um time "
        "pode fazer a um cliente."
    ),
    "Deliver at least one card through the board so a lead time can be observed.": (
        "Entregue ao menos um cartão pelo quadro para que um lead time possa ser observado."
    ),
    (
        "Counting delivered items per period gives Defined-stage teams their first capacity "
        "signal — what Yoshima's coaching practice calls o ritmo do time (the team's rhythm)."
    ): (
        "Contar os itens entregues por período dá aos times no estágio Definido seu primeiro "
        "sinal de capacidade — o que a prática de coaching de Yoshima chama de o ritmo do time."
    ),
    "Deliver work regularly enough that a per-week count becomes meaningful.": (
        "Entregue trabalho com regularidade suficiente para que a contagem semanal faça sentido."
    ),
    "WIP aging": "Envelhecimento do WIP",
    (
        "Watching how long committed items have already been sitting — aging WIP, not just a "
        "headcount — is Defined-stage evidence that the team tracks flow, not only completion."
    ): (
        "Acompanhar há quanto tempo os itens comprometidos estão parados — o envelhecimento do "
        "WIP, não só a contagem — é a evidência do estágio Definido de que o time acompanha o "
        "fluxo, não apenas a conclusão."
    ),
    "Commit at least one card and leave it in flight so its age can be tracked.": (
        "Comprometa ao menos um cartão e deixe-o em andamento para que sua idade possa ser "
        "acompanhada."
    ),
    "Blocker count": "Contagem de bloqueios",
    (
        "Recording blockers explicitly, with a start and end time, is what turns 'we were "
        "stuck' into a number Anderson's ML2 teams can act on."
    ): (
        "Registrar bloqueios explicitamente, com início e fim, é o que transforma 'ficamos "
        "travados' num número sobre o qual os times de ML2 de Anderson podem agir."
    ),
    "Log blockers on cards as they happen, with a category, instead of only in conversation.": (
        "Registre os bloqueios nos cartões quando acontecerem, com uma categoria, em vez de só "
        "comentá-los em conversa."
    ),
    "Work-item types": "Tipos de item de trabalho",
    (
        "Distinguishing types of demand — feature, defect, risk, debt, compliance — is "
        "Anderson's ML2 requirement for classifying work before you can improve how it flows."
    ): (
        "Distinguir os tipos de demanda — funcionalidade, defeito, risco, dívida técnica, "
        "conformidade — é o requisito de ML2 de Anderson para classificar o trabalho antes de "
        "melhorar como ele flui."
    ),
    "Tag delivered cards with more than one value area or demand type as they actually differ.": (
        "Marque os cartões entregues com mais de uma área de valor ou tipo de demanda, conforme "
        "eles realmente diferem."
    ),
    "Lead-time distribution & percentiles": "Distribuição e percentis de lead time",
    (
        "Reporting the full percentile spread (50/70/85/95), not just the mean, is Anderson's "
        "ML3 requirement — averages hide the tail that actually breaks customer promises."
    ): (
        "Relatar toda a faixa de percentis (50/70/85/95), e não só a média, é o requisito de "
        "ML3 de Anderson — médias escondem a cauda que de fato quebra as promessas ao cliente."
    ),
    "Deliver at least {n} cards in the window so the percentile spread stops being a guess.": (
        "Entregue ao menos {n} cartões na janela para que a faixa de percentis deixe de ser um "
        "palpite."
    ),
    "SLE & attainment": "SLE e cumprimento",
    (
        "A committed Service Level Expectation with a measured attainment rate is the "
        "customer-facing promise Anderson's Managed stage exists to keep."
    ): (
        "Uma expectativa de nível de serviço (SLE) assumida, com taxa de cumprimento medida, é "
        "a promessa ao cliente que o estágio Gerenciado de Anderson existe para cumprir."
    ),
    (
        "Set a board SLE (days + target percentile) and deliver enough cards to measure "
        "attainment against it."
    ): (
        "Defina um SLE para o quadro (dias + percentil-alvo) e entregue cartões suficientes "
        "para medir o cumprimento."
    ),
    "Cumulative flow diagram": "Diagrama de fluxo cumulativo",
    (
        "The CFD is Anderson's canonical Managed-stage instrument: it exposes WIP, lead time "
        "and where work is piling up in one picture instead of three separate numbers."
    ): (
        "O CFD é o instrumento canônico do estágio Gerenciado de Anderson: mostra o WIP, o lead "
        "time e onde o trabalho está se acumulando numa só imagem, em vez de três números "
        "separados."
    ),
    (
        "Accumulate at least {n} cards of movement history so the cumulative bands are readable "
        "rather than noise."
    ): (
        "Acumule histórico de movimentação de ao menos {n} cartões para que as faixas "
        "cumulativas sejam legíveis, e não ruído."
    ),
    (
        "Measuring on-time delivery for fixed-date commitments is how Managed-stage teams prove "
        "a class-of-service policy actually works, not just exists on paper."
    ): (
        "Medir a entrega no prazo dos compromissos de data fixa é como os times do estágio "
        "Gerenciado provam que uma política de classe de serviço funciona de verdade, e não só "
        "existe no papel."
    ),
    "Deliver at least one fixed_date card against a due_date.": (
        "Entregue ao menos um cartão de data fixa (fixed_date) com data de entrega (due_date)."
    ),
    "Class-of-service mix": "Mix de classes de serviço",
    (
        "Quantifying the delivered mix across expedite, standard, fixed-date and intangible is "
        "what lets a Managed-stage team see whether its service classes are a real policy or "
        "just labels."
    ): (
        "Quantificar o mix entregue entre urgente, padrão, data fixa e intangível é o que "
        "permite a um time do estágio Gerenciado ver se suas classes de serviço são uma "
        "política real ou só rótulos."
    ),
    "Deliver cards under at least two different service classes.": (
        "Entregue cartões em pelo menos duas classes de serviço diferentes."
    ),
    (
        "Splitting lead time into touch and wait time is Anderson's Managed-stage diagnostic "
        "for where to intervene — Yoshima teaches Brazilian teams to attack the queue first, "
        "not ask people to work faster."
    ): (
        "Dividir o lead time em tempo de trabalho e tempo de espera é o diagnóstico do estágio "
        "Gerenciado de Anderson para saber onde intervir — Yoshima ensina os times brasileiros "
        "a atacar primeiro a fila, e não a pedir que as pessoas trabalhem mais rápido."
    ),
    (
        "Deliver at least {n} cards through activity and queue columns so the touch/wait split "
        "is trustworthy."
    ): (
        "Entregue ao menos {n} cartões passando por colunas de atividade e de fila para que a "
        "divisão trabalho/espera seja confiável."
    ),
    "Monte Carlo forecasts": "Previsões Monte Carlo",
    (
        "Probabilistic forecasting from resampled weekly throughput is Anderson's "
        "Quantitatively Managed hallmark: a date that comes with a stated confidence instead of "
        "a single-point guess."
    ): (
        "A previsão probabilística por reamostragem da vazão semanal é a marca do estágio "
        "Gerenciado quantitativamente de Anderson: uma data que vem com uma confiança "
        "declarada, em vez de um palpite pontual."
    ),
    "Accumulate at least {n} weeks of delivered throughput history to resample from.": (
        "Acumule ao menos {n} semanas de histórico de vazão entregue para reamostrar."
    ),
    (
        "Tracking the coefficient of variation of weekly throughput tells a Quantitatively "
        "Managed team whether its own forecasts can be trusted before it ships them to a "
        "stakeholder."
    ): (
        "Acompanhar o coeficiente de variação da vazão semanal diz a um time Gerenciado "
        "quantitativamente se suas próprias previsões são confiáveis antes de levá-las a um "
        "stakeholder."
    ),
    (
        "Keep delivering for {n}+ weeks so variability is measured over a real sample, not a "
        "handful of lucky weeks."
    ): (
        "Continue entregando por {n}+ semanas para que a variabilidade seja medida numa amostra "
        "real, e não em meia dúzia de semanas de sorte."
    ),
    "Failure demand %": "% de demanda de falha",
    (
        "Separating failure demand from value demand is Anderson's Quantitatively Managed "
        "requirement for pricing the true cost of poor quality upstream."
    ): (
        "Separar a demanda de falha da demanda de valor é o requisito do estágio Gerenciado "
        "quantitativamente de Anderson para precificar o custo real da baixa qualidade a "
        "montante."
    ),
    (
        "Tag at least {n} delivered cards with a demand_type so failure demand has a "
        "denominator worth trusting."
    ): (
        "Marque ao menos {n} cartões entregues com um tipo de demanda (demand_type) para que a "
        "demanda de falha tenha um denominador confiável."
    ),
    "Flow debt (expedite impact)": "Dívida de fluxo (impacto dos urgentes)",
    (
        "Quantifying flow debt — how much slower standard work moves because of expedite "
        "interruptions — is what lets Quantitatively Managed teams price their own "
        "class-of-service policy instead of assuming it is free."
    ): (
        "Quantificar a dívida de fluxo — quanto mais devagar o trabalho padrão anda por causa "
        "das interrupções urgentes — é o que permite aos times Gerenciados quantitativamente "
        "precificar a própria política de classes de serviço, em vez de supor que ela é de "
        "graça."
    ),
    "Deliver enough expedite and standard cards that both have a measurable p85 lead time.": (
        "Entregue cartões urgentes e padrão suficientes para que ambos tenham um lead time p85 "
        "mensurável."
    ),
    "Discovery (upstream) lead time": "Lead time de descoberta (upstream)",
    (
        "Measuring upstream discovery lead time alongside delivery lead time is Anderson's "
        "Quantitatively Managed step toward managing the whole value stream, not just the build "
        "phase."
    ): (
        "Medir o lead time de descoberta no upstream junto com o lead time de entrega é o passo "
        "do estágio Gerenciado quantitativamente de Anderson rumo à gestão de todo o fluxo de "
        "valor, e não só da fase de construção."
    ),
    (
        "Commit at least {n} cards that first spent time upstream so discovery lead time has a "
        "real sample."
    ): (
        "Comprometa ao menos {n} cartões que tenham passado antes pelo upstream para que o lead "
        "time de descoberta tenha uma amostra real."
    ),
    (
        "Checking that observed WIP, throughput and lead time agree via Little's Law is the "
        "statistical proof Anderson demands before anyone trusts a forecast built on top of "
        "them."
    ): (
        "Conferir que WIP observado, vazão e lead time concordam pela Lei de Little é a prova "
        "estatística que Anderson exige antes que alguém confie numa previsão construída sobre "
        "eles."
    ),
    (
        "Deliver a stable, non-empty stream of work so WIP, throughput and lead time can be "
        "reconciled."
    ): (
        "Entregue um fluxo de trabalho estável e não vazio para que WIP, vazão e lead time "
        "possam ser conciliados."
    ),
    "Envelope-to-delivery lead time": "Lead time do envelope até a entrega",
    (
        "Measuring the full envelope-to-delivery lead time — including sealed pre-discovery "
        "time — is Anderson's Optimizing-stage view of the entire customer promise, not only "
        "the visible part of the flow."
    ): (
        "Medir todo o lead time do envelope até a entrega — incluindo o tempo lacrado antes da "
        "descoberta — é a visão do estágio Otimizando de Anderson sobre a promessa inteira ao "
        "cliente, e não só a parte visível do fluxo."
    ),
    (
        "Turn on 'count sealed-envelope time in metrics' for this board and deliver cards that "
        "passed through the envelope."
    ): (
        "Ative 'contar o tempo de envelope lacrado nas métricas' neste quadro e entregue "
        "cartões que passaram pelo envelope."
    ),
    "Bottleneck / queue analysis": "Análise de gargalos / filas",
    (
        "Ranking queues by their wait-time Pareto to find the single worst offender is "
        "Anderson's Optimizing-stage discipline of fixing the constraint instead of everything "
        "at once."
    ): (
        "Ordenar as filas pelo Pareto do tempo de espera para achar a pior delas é a disciplina "
        "do estágio Otimizando de Anderson: corrigir a restrição em vez de tudo ao mesmo tempo."
    ),
    "Deliver enough cards that a wait-time Pareto across queue columns can be ranked.": (
        "Entregue cartões suficientes para que um Pareto do tempo de espera entre as colunas de "
        "fila possa ser ordenado."
    ),
    "Cross-board capability comparison": "Comparação de capacidade entre quadros",
    (
        "Comparing lead-time capability across boards — or before/after a policy change via a "
        "cloned simulator board — is Anderson's Optimizing-stage practice of treating the "
        "process itself as an experiment."
    ): (
        "Comparar a capacidade de lead time entre quadros — ou antes/depois de uma mudança de "
        "política, por meio de um quadro clonado no simulador — é a prática do estágio "
        "Otimizando de Anderson de tratar o próprio processo como um experimento."
    ),
    (
        "Comparing lead-time capability across boards — or before/after a policy change via a "
        "board cloned in the Nagare simulator — is Anderson's Optimizing-stage practice of "
        "treating the process itself as an experiment."
    ): (
        "Comparar a capacidade de lead time entre quadros — ou antes/depois de uma mudança de "
        "política, por meio de um quadro clonado no simulador do Nagare — é a prática do "
        "estágio Otimizando de Anderson de tratar o próprio processo como um experimento."
    ),
    "Stand up at least one more operational board so capability can be compared.": (
        "Monte ao menos mais um quadro operacional para que a capacidade possa ser comparada."
    ),
    "WIP experiment outcomes": "Resultados de experimentos de WIP",
    (
        "Running a WIP experiment and reading the resulting Little's-Law delta is the "
        "Optimizing-stage proof that lowering WIP shortens lead time — Anderson's central "
        "kanban claim made empirical rather than theoretical."
    ): (
        "Rodar um experimento de WIP e ler a variação resultante pela Lei de Little é a prova "
        "do estágio Otimizando de que reduzir o WIP encurta o lead time — a afirmação central "
        "de Anderson sobre kanban, tornada empírica em vez de teórica."
    ),
    "Clone this board into the simulator and run a wip_experiment scenario.": (
        "Clone este quadro no simulador e rode um cenário de experimento de WIP (wip_experiment)."
    ),
    "Run a WIP experiment in the Nagare simulator.": (
        "Rode um experimento de WIP no simulador do Nagare."
    ),
    "Portfolio roll-up across projects": "Consolidação do portfólio entre projetos",
    (
        "Rolling flow metrics up across every project onto one portfolio view is Anderson's "
        "Congruent-stage requirement — flow data that speaks to the business rather than only "
        "to the delivery team."
    ): (
        "Consolidar as métricas de fluxo de todos os projetos numa única visão de portfólio é o "
        "requisito do estágio Congruente de Anderson — dados de fluxo que falam com o negócio, "
        "e não só com o time de entrega."
    ),
    "Deliver work under at least two distinct projects so a portfolio roll-up is possible.": (
        "Entregue trabalho em pelo menos dois projetos distintos para que a consolidação do "
        "portfólio seja possível."
    ),
    "Business-outcome alignment": "Alinhamento com resultados de negócio",
    (
        "Tying flow metrics to explicit business-value categories — feature, defect, risk, "
        "debt, compliance — is Anderson's Congruent-stage bridge between kanban mechanics and "
        "business outcomes, the same dashboard Yoshima insists Brazilian leadership and "
        "delivery teams should both read."
    ): (
        "Ligar as métricas de fluxo a categorias explícitas de valor de negócio — "
        "funcionalidade, defeito, risco, dívida técnica, conformidade — é a ponte do estágio "
        "Congruente de Anderson entre a mecânica do kanban e os resultados de negócio, o mesmo "
        "painel que Yoshima insiste que lideranças e times de entrega brasileiros leiam juntos."
    ),
    "Classify delivered work across at least three distinct value areas.": (
        "Classifique o trabalho entregue em pelo menos três áreas de valor distintas."
    ),
    (
        "ML6 Congruent is fully satisfied — keep monitoring so a regression in any metric is "
        "caught before it erodes the ladder."
    ): (
        "O ML6 Congruente está plenamente atendido — continue monitorando para que uma "
        "regressão em qualquer métrica seja percebida antes de corroer a escada."
    ),
    "{level} is fully satisfied; no further data gaps block the next level.": (
        "{level} está plenamente atendido; nenhuma lacuna de dados bloqueia o próximo nível."
    ),
    # -- flow/forecast.py ------------------------------------------------------
    "item": "item",
    "items": "itens",
    "week": "semana",
    "weeks": "semanas",
    "less often than 95% of the time": "em menos de 95% das vezes",
    "No WIP limits": "Sem limites de WIP",
    "Loose buffers (x2)": "Buffers folgados (x2)",
    "Board policy": "Política do quadro",
    "Tight buffers (x0.6)": "Buffers apertados (x0,6)",
    "Very tight buffers (x0.35)": "Buffers muito apertados (x0,35)",
    "Starved (x0.35 everywhere)": "Sufocado (x0,35 em tudo)",
    "How long to deliver {backlog} {items}?": "Quanto tempo para entregar {backlog} {items}?",
    (
        "A coin-flip date is {optimistic_date} ({optimistic_weeks} {optimistic_word}); the date "
        "worth committing to is {safe_date} ({safe_weeks} {safe_word})."
    ): (
        "A data cara ou coroa é {optimistic_date} ({optimistic_weeks} {optimistic_word}); a "
        "data que vale a pena assumir como compromisso é {safe_date} ({safe_weeks} "
        "{safe_word})."
    ),
    "How many items can we deliver in {days} days?": (
        "Quantos itens conseguimos entregar em {days} dias?"
    ),
    (
        "Plan on {safe_items} {items} by {date} and you will be right {confidence}% of the "
        "time; plan on {optimistic_items} and it is a coin flip."
    ): (
        "Planeje {safe_items} {items} até {date} e você acertará em {confidence}% das vezes; "
        "planeje {optimistic_items} e é cara ou coroa."
    ),
    "Not enough delivered work to compare these policies.": (
        "Trabalho entregue insuficiente para comparar estas políticas."
    ),
    (
        "“{winner}” is the policy to run: 85th-percentile system lead time {lead} days against "
        "{loosest_lead} days under “{loosest}”{lead_change}, while throughput held at "
        "{throughput} items/week{throughput_change}."
    ): (
        "“{winner}” é a política a adotar: lead time do sistema no percentil 85 de {lead} dias "
        "contra {loosest_lead} dias em “{loosest}”{lead_change}, com a vazão mantida em "
        "{throughput} itens/semana{throughput_change}."
    ),
    "{share}% expedite": "{share}% urgente",
    "Not enough standard-class deliveries to measure the cost of expediting.": (
        "Entregas da classe padrão insuficientes para medir o custo dos urgentes."
    ),
    (
        "Going from {from_share}% to {to_share}% expedite pushed the standard class's "
        "85th-percentile lead time from {from_lead} to {to_lead} days{change}."
    ): (
        "Passar de {from_share}% para {to_share}% de urgentes elevou o lead time da classe "
        "padrão no percentil 85 de {from_lead} para {to_lead} dias{change}."
    ),
    "No policy produced enough delivered work to judge.": (
        "Nenhuma política produziu trabalho entregue suficiente para avaliar."
    ),
    "Replayed {arrivals} real arrivals from this board through {policies} policies.": (
        "{arrivals} chegadas reais deste quadro reproduzidas em {policies} políticas."
    ),
    "Lead time (avg)": "Lead time (média)",
    "Lead time (85th)": "Lead time (percentil 85)",
    "Customer lead time (avg)": "Lead time do cliente (média)",
    "the baseline run": "a execução de referência",
    "“{baseline}” is the only run with enough delivered work to compare.": (
        "“{baseline}” é a única execução com trabalho entregue suficiente para comparar."
    ),
    (
        "“{baseline}” is still the best of these {runs} runs: {lead} days at the 85th "
        "percentile on {throughput} items/week. Nothing tried here beat it without costing "
        "delivery."
    ): (
        "“{baseline}” continua sendo a melhor destas {runs} execuções: {lead} dias no percentil "
        "85 com {throughput} itens/semana. Nada do que foi testado aqui a superou sem "
        "prejudicar a entrega."
    ),
    (
        "“{winner}” wins: 85th-percentile lead time {lead} days ({change}% vs “{baseline}”) at "
        "{throughput} items/week{throughput_change}."
    ): (
        "“{winner}” vence: lead time no percentil 85 de {lead} dias ({change}% vs. "
        "“{baseline}”) com {throughput} itens/semana{throughput_change}."
    ),
    (
        "“{winner}” wins: 85th-percentile lead time {lead} days at {throughput} "
        "items/week{throughput_change}."
    ): (
        "“{winner}” vence: lead time no percentil 85 de {lead} dias com {throughput} "
        "itens/semana{throughput_change}."
    ),
    "Throughput has been steady enough that the risk band is a single week.": (
        "A vazão tem sido estável o bastante para que a faixa de risco seja de uma única semana."
    ),
    (
        "The {spread}-{weeks_word} gap between them is the cost of throughput variability, not "
        "of the work itself."
    ): (
        "A diferença de {spread} {weeks_word} entre elas é o custo da variabilidade da vazão, "
        "não do trabalho em si."
    ),
    (
        "Dividing the backlog by average throughput would have promised {naive} {weeks_word} — "
        "a date this simulation only reaches {probability}."
    ): (
        "Dividir o backlog pela vazão média teria prometido {naive} {weeks_word} — uma data que "
        "esta simulação só atinge {probability}."
    ),
    "about {confidence}% of the time": "em cerca de {confidence}% das vezes",
    "Those {gap} {items} are the negotiating room variability takes away from you.": (
        "A diferença de {gap} {items} é a margem de negociação que a variabilidade tira de você."
    ),
    "Average throughput alone would have promised {naive}.": (
        "Só a vazão média teria prometido {naive}."
    ),
    (
        "Average work in progress fell from {loosest_wip} to {wip} items ({change}%) — lead "
        "time tracked it almost exactly, which is Little's Law doing its job: the only way to "
        "finish sooner is to start less."
    ): (
        "O trabalho em andamento médio caiu de {loosest_wip} para {wip} itens ({change}%) — o "
        "lead time acompanhou quase exatamente, que é a Lei de Little fazendo seu trabalho: o "
        "único jeito de terminar antes é começar menos."
    ),
    (
        "Note the honest part: end-to-end customer lead time barely moved ({change}%). Tight "
        "WIP does not make the queue disappear, it moves it in front of the commitment point "
        "where it is still visible, still negotiable, and not yet a promise."
    ): (
        "Repare na parte honesta: o lead time do cliente, de ponta a ponta, quase não se mexeu "
        "({change}%). WIP apertado não faz a fila sumir; ele a move para antes do ponto de "
        "compromisso, onde ela continua visível, continua negociável e ainda não é uma "
        "promessa."
    ),
    (
        "The expedited items themselves came through in {lead} days at the 85th percentile — "
        "the queue did not get shorter, it got reordered."
    ): (
        "Os próprios itens urgentes passaram em {lead} dias no percentil 85 — a fila não ficou "
        "menor, foi reordenada."
    ),
    (
        "That is roughly {delay} days of delay imposed on the standard class for every extra "
        "item somebody called urgent."
    ): (
        "Isso dá cerca de {delay} dias de atraso impostos à classe padrão para cada item a mais "
        "que alguém chamou de urgente."
    ),
    (
        "Total throughput moved {change}% — expediting does not create capacity, it only "
        "decides who waits."
    ): ("A vazão total variou {change}% — urgência não cria capacidade, só decide quem espera."),
    "The board itself delivered {throughput} items/week over the same demand.": (
        "O próprio quadro entregou {throughput} itens/semana com a mesma demanda."
    ),
    "Measured against “{baseline}”:": "Em comparação com “{baseline}”:",
    "It carries {change}% work in progress to do it.": (
        "Para isso, carrega {change}% de trabalho em andamento."
    ),
    "Recommended policy inside that run: “{policy}”.": (
        "Política recomendada dentro dessa execução: “{policy}”."
    ),
    (
        "{confidence}% confidence: all {backlog} {items} delivered within {weeks} {weeks_word} "
        "— by {date}."
    ): (
        "{confidence}% de confiança: o backlog de {backlog} {items} fica pronto em até {weeks} "
        "{weeks_word}, ou seja, até {date}."
    ),
    "{confidence}% confidence: {value} {items} or more by {date}.": (
        "{confidence}% de confiança: {value} {items} ou mais até {date}."
    ),
    "Configuration {n}": "Configuração {n}",
    (
        "Past that point the trade turns: “{policy}” cut throughput to {throughput} items/week "
        "with the bottleneck ({bottleneck}) only {utilization}% busy — the limits are now below "
        "the team's capacity and the board is starving."
    ): (
        "Passado esse ponto, a troca se inverte: “{policy}” derrubou a vazão para {throughput} "
        "itens/semana, com o gargalo ({bottleneck}) ocupado só {utilization}% do tempo — os "
        "limites agora estão abaixo da capacidade do time e o quadro está sufocado."
    ),
    (
        "With this demand no WIP limit shortened the 85th-percentile system lead time without "
        "costing throughput: “{reference}” already finishes in {lead} days at {throughput} "
        "items/week. The board has slack, so the limits make no difference here."
    ): (
        "Com essa demanda, nenhum limite de WIP encurtou o lead time do sistema no percentil 85 "
        "sem custar vazão: “{reference}” já termina em {lead} dias, com {throughput} "
        "itens/semana. O quadro tem folga, então os limites não fazem diferença aqui."
    ),
    "Tighter limits only starve it: “{policy}” cut throughput to {throughput} items/week.": (
        "Limites mais apertados só o sufocam: “{policy}” derrubou a vazão para {throughput} "
        "itens/semana."
    ),
    "Keep the current policy and test again with more arrivals per week.": (
        "Mantenha a política atual e teste de novo com mais chegadas por semana."
    ),
    (
        "Past that point the trade turns: “{policy}” cut throughput to {throughput} items/week "
        "— the limits are now below the team's capacity and the board is starving."
    ): (
        "Passado esse ponto, a troca se inverte: “{policy}” derrubou a vazão para {throughput} "
        "itens/semana — os limites agora estão abaixo da capacidade do time e o quadro está "
        "sufocado."
    ),
    "Policy {n}": "Política {n}",
    "Forecast (50%)": "Previsão (50%)",
    "Forecast (85%)": "Previsão (85%)",
    "Forecast (95%)": "Previsão (95%)",
    "“{run}” forecasts {forecast} at 85% confidence{change}.": (
        "“{run}” prevê {forecast} com 85% de confiança{change}."
    ),
    # -- routers/simulator.py --------------------------------------------------
    "Monte Carlo When": "Monte Carlo: quando",
    "Monte Carlo How Many": "Monte Carlo: quantos",
    "Wip Experiment": "Experimento de WIP",
    "Class Of Service Mix": "Mix de classes de serviço",
    "Replay": "Reprodução",
    "expedite": "urgente",
    "standard": "padrão",
    "fixed_date": "de data fixa",
    "intangible": "intangível",
    "Removed {count} card(s) and their history.": (
        "{count} cartão(ões) removido(s), com o histórico."
    ),
    "Simulated {service_class} demand #{number}": "Demanda {service_class} simulada nº {number}",
    "Simulator": "Simulador",
    # ---- Reports (24/11/2026)
    "{first} to {last}": "{first} a {last}",
    "Month of {month}": "Mês de {month}",
    "Week of {first} to {last}": "Semana de {first} a {last}",
    "Nothing in this period.": "Nada neste período.",
    "No client": "Sem cliente",
    "No project": "Sem projeto",
    "Deliveries and pace": "Entregas e ritmo",
    "Due dates and aging": "Prazo e envelhecidos",
    "Blockers and classes of service": "Bloqueios e classes de serviço",
    "Little's Law": "Lei de Little",
    "Delivery review": "Revisão de entrega",
    "Project status": "Status de projeto",
    "Every project": "Todos os projetos",
    "Hours": "Horas",
    "Product portfolio": "Portfólio dos produtos",
    "Risks and blockers": "Riscos e bloqueios",
    "queue": "fila",
    "activity": "atividade",
    "envelope": "envelope",
    "done": "entregue",
    "Where the work waits": "Onde o trabalho espera",
    "whole flow": "fluxo inteiro",
    "group": "grupo",
    "column": "coluna",
    "minimum": "mínimo",
    "maximum": "máximo",
    "Policy exceptions": "Exceções de política",
    "Lead time (50th pct)": "Lead time (percentil 50)",
    "Total": "Total",
    "By client": "Por cliente",
    "By project": "Por projeto",
    "Product": "Produto",
    "Previous period": "Período anterior",
    "Change": "Variação",
    "Past the 85th percentile": "Acima do percentil 85",
    "Blocked now": "Bloqueados agora",
    "Overview": "Visão geral",
    "Causes, heaviest first": "Causas, das mais pesadas às mais leves",
    "Most blocked cards": "Cartões mais bloqueados",
    "Time in each column": "Tempo em cada coluna",
    "Where the work waits most": "Onde o trabalho mais espera",
    "Passed over a WIP limit": "Passagens por cima do limite de WIP",
    "WIP limit changes": "Mudanças de limite de WIP",
    "Class of service changes": "Trocas de classe de serviço",
    "Half of the delivered work finished within this many days.": (
        "Metade do que foi entregue ficou pronta em até tantos dias."
    ),
    "The project has no card yet.": "O projeto ainda não tem cartões.",
    "Hours by card": "Horas por cartão",
    "No hours logged on the project in this period.": (
        "Nenhuma hora lançada no projeto neste período."
    ),
    "Delivered and remaining": "Entregue × restante",
    "Risks": "Riscos",
    "Project hours": "Horas do projeto",
    "The client is the one of each card's project.": "O cliente é o do projeto de cada cartão.",
    "Products side by side": "Produtos lado a lado",
    (
        "Time worked (activity columns) against time waiting (queue columns), for the cards "
        "delivered in the period."
    ): (
        "Tempo trabalhado (colunas de atividade) contra tempo parado esperando (colunas de "
        "fila), nos cartões entregues no período."
    ),
    "How long the cards that left each column in the period stayed in it.": (
        "Quanto tempo ficaram em cada coluna os cartões que saíram dela no período."
    ),
    "Expedite cards that went into a column already at its WIP limit.": (
        "Cartões urgentes que entraram numa coluna que já estava no limite de WIP."
    ),
    (
        "A board's week or month against the previous one: deliveries and pace, due dates and "
        "aging, blockers and classes of service, Little's Law."
    ): (
        "A semana ou o mês de um quadro contra o período anterior: entregas e ritmo, prazo e "
        "envelhecidos, bloqueios e classes de serviço, Lei de Little."
    ),
    (
        "A project: delivered and remaining, the risks (blocked and aging cards) and the hours "
        "logged in the period."
    ): (
        "Um projeto: entregue × restante, os riscos (cartões bloqueados e envelhecidos) e as "
        "horas lançadas no período."
    ),
    (
        "Hours logged in the period by client and by project, against the previous period. The "
        "basis for billing."
    ): (
        "Horas lançadas no período por cliente e por projeto, contra o período anterior. A base "
        "do faturamento."
    ),
    (
        "Every product your profile opens, side by side: throughput and its trend, lead time, "
        "work in progress, aging and blocked cards."
    ): (
        "Todos os produtos que o seu perfil abre, lado a lado: vazão e tendência, lead time, "
        "WIP, envelhecidos e bloqueados."
    ),
    (
        "The causes of blockers by weight, blocked time, the cards blocked now and the causes "
        "that come back."
    ): (
        "As causas de bloqueio por peso, o tempo bloqueado, os cartões bloqueados agora e as "
        "causas que se repetem."
    ),
    (
        "Time in each column, flow efficiency (worked against waiting) and the column that holds "
        "the flow most."
    ): (
        "Tempo em cada coluna, eficiência de fluxo (trabalhado × esperando) e a coluna que mais "
        "segura o fluxo."
    ),
    (
        "Moves out of a column without its exit criteria ticked, expedite cards that passed "
        "over a WIP limit, WIP limit changes and class of service changes."
    ): (
        "Saídas de coluna sem os critérios de saída marcados, urgentes que passaram por cima do "
        "limite de WIP, mudanças de limite de WIP e trocas de classe de serviço."
    ),
    "yes": "sim",
    "no": "não",
    "What was delivered": "O que foi entregue",
    "Nothing was delivered in this period.": "Nada foi entregue neste período.",
    "Service level expectation: {percentile}% of the work delivered within {days} days.": (
        "Expectativa de nível de serviço (SLE): {percentile}% do trabalho entregue em até {days} "
        "dias."
    ),
    "This board has no service level expectation (SLE) set.": (
        "Este quadro não tem expectativa de nível de serviço (SLE) definida."
    ),
    "Cards in progress past the 85th percentile or the SLE at the end of the period": (
        "Cartões em andamento acima do percentil 85 ou do SLE no fim do período"
    ),
    "No card in progress past the 85th percentile or the SLE.": (
        "Nenhum cartão em andamento acima do percentil 85 ou do SLE."
    ),
    "Blocked days by cause": "Dias bloqueados por causa",
    "No blocker in this period.": "Nenhum bloqueio neste período.",
    "Classes of service delivered": "Classes de serviço entregues",
    "Open cards by column": "Cartões abertos por coluna",
    "The project has no open card.": "O projeto não tem cartão aberto.",
    "Delivered in the period": "Entregues no período",
    "Blocked or aging cards": "Cartões bloqueados ou envelhecidos",
    "No card of the project is blocked or aging.": (
        "Nenhum cartão do projeto está bloqueado ou envelhecido."
    ),
    "Hours in the period": "Horas no período",
    "Card": "Cartão",
    "Every product your profile opens. Open a product to read its delivery review.": (
        "Todos os produtos que o seu perfil abre. Abra um produto para ler a revisão de entrega "
        "dele."
    ),
    (
        "Passes over a WIP limit and WIP limit changes are kept only from the update that "
        "started recording them; earlier periods show none."
    ): (
        "As passagens por cima do limite de WIP e as mudanças de limite só existem a partir da "
        "atualização que passou a gravá-las; períodos anteriores não mostram nenhuma."
    ),
    "Delivered on": "Entregue em",
    "Project": "Projeto",
    "Class of service": "Classe de serviço",
    "Lead time (days)": "Lead time (dias)",
    "Within the SLE": "Dentro do SLE",
    "Age": "Idade",
    "Past the": "Acima do",
    "Blocked": "Bloqueado",
    "Share": "Participação",
    "Delivered so far": "Entregues até agora",
    "In progress": "Em andamento",
    "Not started": "A fazer",
    "Why": "Por quê",
    "No hours logged in this period.": "Nenhuma hora lançada neste período.",
    "Causes that came back in the period: {causes}.": (
        "Causas que se repetiram no período: {causes}."
    ),
    "No cause came back more than once in the period.": "Nenhuma causa se repetiu no período.",
    "No card is blocked at the end of the period.": "Nenhum cartão bloqueado no fim do período.",
    "No card left a column in this period.": "Nenhum cartão saiu de uma coluna neste período.",
    "Waiting days by queue column": "Dias de espera por coluna de fila",
    "No waiting in this period.": "Nenhuma espera neste período.",
    "The column that holds the flow most is {column}: {share}% of the waiting.": (
        "A coluna que mais segura o fluxo é {column}: {share}% da espera."
    ),
    "No card passed over a WIP limit in this period.": (
        "Nenhum cartão passou por cima do limite de WIP neste período."
    ),
    "No WIP limit changed in this period.": "Nenhum limite de WIP mudou neste período.",
    "No card changed its class of service in this period.": (
        "Nenhum cartão trocou de classe de serviço neste período."
    ),
    "SLE": "SLE",
    (
        "Observed average WIP divided by throughput × lead time. Near 1.0 the flow is stable and "
        "the other numbers can be trusted."
    ): (
        "WIP médio observado dividido por vazão × lead time. Perto de 1,0 o fluxo está estável e "
        "os outros números são confiáveis."
    ),
    "Clients": "Clientes",
    "Projects": "Projetos",
    "Client": "Cliente",
    "Key": "Chave",
    "No product to show.": "Nenhum produto para mostrar.",
    "Blockers": "Bloqueios",
    "Cards affected": "Cartões afetados",
    "Blocker duration (85th pct)": "Duração do bloqueio (percentil 85)",
    "Cause": "Causa",
    "Mean duration": "Duração média",
    "Cumulative": "Acumulado",
    "Reason": "Motivo",
    "Since": "Desde",
    "Still blocked": "Ainda bloqueado",
    "Days worked": "Dias trabalhados",
    "Days waiting": "Dias esperando",
    "Median card efficiency": "Eficiência mediana por cartão",
    "Kind": "Tipo",
    "Cards that left it": "Cartões que saíram",
    "Time in the column (50th pct)": "Tempo na coluna (percentil 50)",
    "Time in the column (85th pct)": "Tempo na coluna (percentil 85)",
    "Share of the lead time": "Parte do lead time",
    "When": "Quando",
    "Into the column": "Para a coluna",
    "By": "Por",
    "Where": "Onde",
    "Limit": "Limite",
    "Before → after": "Antes → depois",
    "blocked": "bloqueado",
    "past the SLE": "acima do SLE",
    "past the 85th percentile": "acima do percentil 85",
    "Indicator": "Indicador",
    "Value": "Valor",
    "Unit": "Unidade",
    "Change (%)": "Variação (%)",
    "Period": "Período",
    "Generated at": "Gerado em",
    "Week of {day}": "Semana de {day}",
    # ---- Reports, onda 2: REP-09 previsto × realizado (25/11/2026)
    "Forecast against actual": "Previsto × realizado",
    "Each forecast registered from the Monte Carlo panel of the Metrics and whether "
    "it came true: how far to trust the dates given to clients.": (
        "Cada previsão registrada no painel de Monte Carlo das Métricas e se ela se cumpriu: "
        "o quanto confiar nas datas dadas aos clientes."
    ),
    "When will {count} items be done?": "Quando os {count} itens ficam prontos?",
    "How many items by {date}?": "Quantos itens até {date}?",
    "{count} or more": "{count} ou mais",
    "{done} of {total} delivered": "{done} de {total} entregues",
    "{count} so far": "{count} até agora",
    "{count} delivered": "{count} entregues",
    "Open": "Em aberto",
    "Met (within the {level}% forecast)": "Cumprida (dentro da previsão de {level}%)",
    "Missed, within the {level}% forecast": "Não cumprida; dentro da previsão de {level}%",
    "Missed, beyond every level": "Não cumprida, além de todos os níveis",
    "Missed": "Não cumprida",
    "Forecasts registered": "Previsões registradas",
    "Forecasts decided": "Previsões decididas",
    "Met or missed at the {level}% level within the period.": (
        "Cumpridas ou não no nível de {level}% dentro do período."
    ),
    "Met at {level}%": "Cumpridas a {level}%",
    "Hit rate at {level}%": "Acerto a {level}%",
    "Well calibrated, it stays close to {level}%.": "Bem calibrado, fica perto de {level}%.",
    "Still open": "Ainda em aberto",
    "Registered on": "Registrada em",
    "Question": "Pergunta",
    "Forecast at {level}%": "Previsão a {level}%",
    "50% to 95%": "De 50% a 95%",
    "Actual": "Realizado",
    "Result": "Resultado",
    "No forecast was open in this period. Register one with the button in the "
    "Monte Carlo panel of the Metrics.": (
        "Nenhuma previsão em aberto neste período. Registre uma pelo botão do painel de "
        "Monte Carlo das Métricas."
    ),
    "Confidence": "Confiança",
    "Met": "Cumpridas",
    "Decided": "Decididas",
    "Hit rate": "Acerto",
    "No forecast decided yet.": "Nenhuma previsão decidida ainda.",
    "The {level}% level is read as the promise: the date or the quantity given to the client.": (
        "O nível de {level}% vale como a promessa: a data ou a quantidade dada ao cliente."
    ),
    "Forecasts": "Previsões",
    "Forecasts registered in the period or still open in it, checked against "
    "the deliveries made after each one (only the project's, when it names one).": (
        "Previsões registradas no período ou ainda em aberto nele, conferidas com as entregas "
        "feitas depois de cada uma (só as do projeto, quando ela tem um)."
    ),
    "Calibration": "Calibração",
    "Every forecast registered up to the end of the period. Well "
    "calibrated forecasts are met about as often as their confidence: "
    "the 85% ones about 85 times in 100.": (
        "Todas as previsões registradas até o fim do período. Previsões bem calibradas se "
        "cumprem mais ou menos na proporção da confiança: as de 85%, umas 85 vezes em 100."
    ),
    # NGK-126: avisos do sino sobre cartoes
    "{key} was blocked by {name}": "{key} foi bloqueado por {name}",
    "{title} — reason: {reason}": "{title} — motivo: {reason}",
    "{name} mentioned you on {key}": "{name} mencionou você em {key}",
    "{key} passed the board's SLE ({days} days)": "{key} passou do SLE do quadro ({days} dias)",
    # NGK-245: o projeto saiu da espera
    "{name} is off hold: {n} card passed the board's SLE meanwhile": (
        "{name} saiu da espera: {n} cartão passou do SLE do quadro nesse tempo"
    ),
    "{name} is off hold: {n} cards passed the board's SLE meanwhile": (
        "{name} saiu da espera: {n} cartões passaram do SLE do quadro nesse tempo"
    ),
    "{keys} and {n} more": "{keys} e mais {n}",
    "a slot opened": "abriu uma vaga",
    # NGK-121: aviso do relatorio agendado
    "{code} {title} was issued": "{code} {title} foi emitido",
    "Scheduled report · {period}": "Relatório agendado · {period}",
    # ---- Reports, onda 4 (NGK-122): REP-08 demanda e capacidade
    "Demand and capacity": "Demanda e capacidade",
    (
        "Arrivals against deliveries week by week (does the stock grow?), the mix by demand type "
        "and class of service, and the failure demand."
    ): (
        "Chegadas contra entregas semana a semana (o estoque cresce?), a mistura por tipo de "
        "demanda e por classe de serviço, e a demanda de falha."
    ),
    "Arrived": "Chegaram",
    "Cards that entered the flow in the period.": "Cartões que entraram no fluxo no período.",
    "Arrived minus delivered": "Chegaram menos entregues",
    "Above zero the stock grows: more arrives than the team delivers.": (
        "Acima de zero o estoque cresce: chega mais do que a equipe entrega."
    ),
    "Stock at the end": "Estoque no fim",
    "Cards in the flow, arrived and not delivered, at the end of the period.": (
        "Cartões no fluxo, que chegaram e não foram entregues, no fim do período."
    ),
    (
        "Share of the deliveries that fixed something delivered before: work the customer would "
        "rather not have needed."
    ): (
        "Parte das entregas que corrigiu algo entregue antes: trabalho que o cliente preferia "
        "não ter precisado."
    ),
    "The stock grew from {start} to {end} cards: more arrived than was delivered.": (
        "O estoque cresceu de {start} para {end} cartões: chegou mais do que foi entregue."
    ),
    "The stock went down from {start} to {end} cards: the team delivered more than arrived.": (
        "O estoque caiu de {start} para {end} cartões: a equipe entregou mais do que chegou."
    ),
    "The stock stayed at {count} cards.": "O estoque ficou em {count} cartões.",
    "Arrivals against deliveries": "Chegadas contra entregas",
    (
        "A card arrives when it enters the flow and leaves when it is delivered; what arrived "
        "and was not delivered is the stock."
    ): (
        "Um cartão chega quando entra no fluxo e sai quando é entregue; o que chegou e não foi "
        "entregue é o estoque."
    ),
    "Week by week": "Semana a semana",
    "Stock at the end of the week": "Estoque no fim da semana",
    "Demand mix": "Mistura da demanda",
    "Demand type": "Tipo de demanda",
    "Share of the deliveries": "Parte das entregas",
    "By demand type": "Por tipo de demanda",
    "Share of the arrivals": "Parte das chegadas",
    "By class of service": "Por classe de serviço",
    "Nothing arrived or was delivered in this period.": (
        "Nada chegou nem foi entregue neste período."
    ),
    # REP-10 datas fixas
    "Fixed dates": "Datas fixas",
    (
        "Fixed-date cards delivered on time or late, by client and by project, and the open ones "
        "overdue or due in the next 14 days."
    ): (
        "Cartões de data fixa entregues no prazo ou atrasados, por cliente e por projeto, e os "
        "abertos vencidos ou que vencem nos próximos 14 dias."
    ),
    "On time": "No prazo",
    "Late": "Atrasados",
    "On time (%)": "No prazo (%)",
    "Mean delay": "Atraso médio",
    "Delivered late": "Entregues com atraso",
    "Due dates at risk": "Próximos vencimentos em risco",
    "Delivered with a fixed date": "Entregues com data fixa",
    "Overdue now": "Vencidos agora",
    "Due in the next {days} days": "Vencem nos próximos {days} dias",
    "Fixed-date cards without a due date are left out: {count}.": (
        "Cartões de data fixa sem data de vencimento ficaram de fora: {count}."
    ),
    (
        "A card is on time when it is delivered by the end of its due day, in the workspace's "
        "time zone."
    ): (
        "O cartão está no prazo quando é entregue até o fim do dia do vencimento, no fuso do "
        "workspace."
    ),
    (
        "Fixed-date cards still open at the end of the period that are overdue or due in the "
        "next {days} days."
    ): (
        "Cartões de data fixa ainda abertos no fim do período que estão vencidos ou vencem nos "
        "próximos {days} dias."
    ),
    "overdue": "vencido",
    "due soon": "vence logo",
    "No fixed-date card was delivered in this period.": (
        "Nenhum cartão de data fixa foi entregue neste período."
    ),
    "No fixed-date card was delivered late in this period.": (
        "Nenhum cartão de data fixa foi entregue com atraso neste período."
    ),
    "No open fixed-date card is overdue or due in the next {days} days.": (
        "Nenhum cartão de data fixa aberto está vencido ou vence nos próximos {days} dias."
    ),
    "Due date": "Vencimento",
    "Days late": "Dias de atraso",
    "Days left": "Dias que faltam",
    "Situation": "Situação",
    # REP-06 cartoes fora do prazo
    "Late cards": "Cartões fora do prazo",
    (
        "The cards delivered above the 85th percentile of the period: how long they stayed in "
        "each column and whether they were blocked. A basis for the retrospective."
    ): (
        "Os cartões entregues acima do percentil 85 do período: quanto tempo ficaram em cada "
        "coluna e se ficaram bloqueados. Base para a retrospectiva."
    ),
    (
        "Late here means a lead time above {days} days, the 85th percentile of the {count} cards "
        "delivered in the period."
    ): (
        "Fora do prazo aqui é lead time acima de {days} dias, o percentil 85 dos {count} "
        "cartões entregues no período."
    ),
    (
        "Only {count} cards were delivered in the period, too few for a percentile: late here "
        "means a lead time above the board's SLE, {days} days."
    ): (
        "Só {count} cartões foram entregues no período, poucos para um percentil: fora do "
        "prazo aqui é lead time acima do SLE do quadro, {days} dias."
    ),
    (
        "Only {count} cards were delivered in the period, too few for a percentile, and the "
        "board has no SLE: there is no limit to compare with."
    ): (
        "Só {count} cartões foram entregues no período, poucos para um percentil, e o quadro "
        "não tem SLE: não há limite para comparar."
    ),
    "For the retrospective: where the cards that took longest to deliver spent their time.": (
        "Para a retrospectiva: onde os cartões que mais demoraram a ser entregues passaram o tempo."
    ),
    "Cards delivered late": "Cartões entregues fora do prazo",
    "Days in each column of the flow, all visits added up.": (
        "Dias em cada coluna do fluxo, somando todas as passagens."
    ),
    "No card was delivered late in this period.": (
        "Nenhum cartão foi entregue fora do prazo neste período."
    ),
    "Where the late cards waited": "Onde os cartões fora do prazo esperaram",
    "Days in each column, the late cards together": (
        "Dias em cada coluna, os cartões fora do prazo somados"
    ),
    "Late above": "Fora do prazo acima de",
    "Share late": "Parte fora do prazo",
    # REP-15 pessoas e foco
    "People and focus": "Pessoas e foco",
    (
        "Per person: hours logged, cards worked and how many cards at the same time. Focus and "
        "overload, never a ranking. Only for whoever manages the workspace."
    ): (
        "Por pessoa: horas lançadas, cartões em que trabalhou e quantos cartões ao mesmo "
        "tempo. Foco e sobrecarga, nunca um ranking. Só para quem administra o workspace."
    ),
    (
        "This report is about focus and overload, not productivity: many cards at the same time "
        "means switching between them and waiting. Read it with the team; do not rank people by "
        "it."
    ): (
        "Este relatório é sobre foco e sobrecarga, não sobre produtividade: muitos cartões ao "
        "mesmo tempo significam trocar de um para o outro e esperar. Leia com a equipe; não "
        "faça ranking de pessoas com ele."
    ),
    "Per person": "Por pessoa",
    (
        "In alphabetical order. A card counts for whoever it was assigned to while it "
        "was in the flow and not delivered (in any column, before the commitment point "
        "too), read at the end of each day of the period from the card's history, or for "
        "whoever logged hours on it."
    ): (
        "Em ordem alfabética. Um cartão conta para quem era o responsável enquanto ele estava "
        "no fluxo e não entregue (em qualquer coluna, também antes do ponto de compromisso), "
        "lido no fim de cada dia do período pelo histórico do cartão, ou para quem lançou "
        "horas nele."
    ),
    "Nobody was assigned to a card in progress or logged hours.": (
        "Ninguém foi responsável por cartão em andamento nem lançou horas."
    ),
    "Person": "Pessoa",
    "Cards worked": "Cartões trabalhados",
    "Cards with hours": "Cartões com horas",
    "Cards at the same time (average)": "Cartões ao mesmo tempo (média)",
    "Cards at the same time (maximum)": "Cartões ao mesmo tempo (máximo)",
    # REP-07 lista de cartoes livre
    "Card list": "Lista de cartões",
    (
        "A free list of cards: filter by board, project, client, class of service, tag, column "
        "and the period they were created or delivered in, choose the columns and save the "
        "filter. Read live only: not issued nor scheduled."
    ): (
        "Uma lista livre de cartões: filtre por quadro, projeto, cliente, classe de serviço, "
        "etiqueta, coluna e o período em que foram criados ou entregues, escolha as colunas e "
        "salve o filtro. Só ao vivo: não é emitida nem agendada."
    ),
    "Board": "Quadro",
    "Card type": "Tipo de cartão",
    "Assignee": "Responsável",
    "Tags": "Etiquetas",
    "Tag": "Etiqueta",
    "Created on": "Criado em",
    "Committed on": "Comprometido em",
    "Cards delivered in the period.": "Cartões entregues no período.",
    "Cards created in the period.": "Cartões criados no período.",
    "Every board": "Todos os quadros",
    "Showing the first {shown} of {total} cards; narrow the filters to see the rest.": (
        "Mostrando os primeiros {shown} de {total} cartões; estreite os filtros para ver o resto."
    ),
    "No card matches these filters.": "Nenhum cartão com estes filtros.",
    "Not delivered": "Não entregues",
    # REP-12 evolucao da maturidade
    "Maturity over time (KMM)": "Evolução da maturidade (KMM)",
    (
        "The board's Kanban Maturity Model level month by month over the last 12 months, "
        "recalculated from its history, and the practices met or lost from one month to the next."
    ): (
        "O nível do Kanban Maturity Model do quadro mês a mês nos últimos 12 meses, "
        "recalculado pelo histórico dele, e as práticas atendidas ou perdidas de um mês para o "
        "outro."
    ),
    "Where the board is": "Onde o quadro está",
    "Month by month": "Mês a mês",
    "Maturity level (ML)": "Nível de maturidade (ML)",
    "Overall readiness": "Prontidão geral",
    "Practices met": "Práticas atendidas",
    (
        "The last month against the one before it. Recalculated from the board's history: at the "
        "end of each month, the maturity model of the {days} days before it, as the Metrics "
        "would have shown it then. The workspace's counts (operational boards, WIP experiments) "
        "are today's."
    ): (
        "O último mês contra o anterior. Recalculado pelo histórico do quadro: no fim de cada "
        "mês, o modelo de maturidade dos {days} dias anteriores, como as Métricas teriam "
        "mostrado naquele dia. As contagens do workspace (quadros operacionais, experimentos "
        "de WIP) são as de hoje."
    ),
    "The board did not exist yet": "O quadro ainda não existia",
    "The highest level whose practices the board meets (80% or more).": (
        "O nível mais alto cujas práticas o quadro atende (80% ou mais)."
    ),
    "The board did not exist in these months.": "O quadro não existia nestes meses.",
    "Overall readiness by month": "Prontidão geral por mês",
    "From {first} ({first_level}) to {last} ({last_level}).": (
        "De {first} ({first_level}) a {last} ({last_level})."
    ),
    "Level": "Nível",
    "Met from this month on": "Atendidas a partir deste mês",
    "Lost this month": "Perdidas neste mês",
    # REP-14 aceite na homologacao
    "Acceptance in homologation": "Aceite na homologação",
    (
        "The cards that were in the homologation column (by default the one before the "
        "delivery): how long they stayed, accepted, returned for a retest, still waiting."
    ): (
        "Os cartões que passaram pela coluna de homologação (por padrão a que vem antes da "
        "entrega): quanto tempo ficaram, aceitos, devolvidos para reteste, ainda esperando."
    ),
    "accepted": "aceito",
    "returned": "devolvido",
    "waiting": "esperando",
    "moved to {column}": "foi para {column}",
    "Card by card": "Cartão a cartão",
    (
        "The cards that were in the homologation column during the period, as they stood at its "
        "end."
    ): (
        "Os cartões que estiveram na coluna de homologação durante o período, como estavam no "
        "fim dele."
    ),
    (
        "Homologation column: {column}. Accepted: moved from it to {delivery}. Returned: sent "
        "back from it as a recorded rework, or (data from before the rework) there is a card "
        "tagged {tag}<card key>, the way the acceptance kit recorded a rejection; a card "
        "returned and later accepted, or returned and still waiting, counts in both."
    ): (
        "Coluna de homologação: {column}. Aceito: saiu dela para {delivery}. Devolvido: voltou "
        "dela como devolução registrada ou (dados de antes da devolução) há um cartão com a "
        "etiqueta {tag}<chave do cartão>, o jeito como o kit de aceite registrava uma "
        "reprovação; o cartão devolvido e depois aceito, ou devolvido e ainda esperando, conta "
        "nos dois."
    ),
    "Returns (reason)": "Devoluções (motivo)",
    "No card was in the homologation column in this period.": (
        "Nenhum cartão esteve na coluna de homologação neste período."
    ),
    "Cards in homologation": "Cartões na homologação",
    "Accepted": "Aceitos",
    "Returned": "Devolvidos",
    "Still waiting": "Ainda esperando",
    "Days to acceptance (median)": "Dias até o aceite (mediana)",
    "In homologation since": "Na homologação desde",
    "Days in homologation": "Dias na homologação",
    "Retest cards": "Cartões de reteste",
    "Accepted on": "Aceito em",
    # NGK-132: WIP como sinal e volta como retrabalho (DV4-DV6)
    "Acceptance criteria not met": "Critério de aceite não atendido",
    "Requirement changed or missing": "Requisito mudou ou faltou",
    "Technical impediment": "Impedimento técnico",
    "Rework rate": "Taxa de devolução",
    "Delivered items that were sent back at least once (a recorded rework) before delivery.": (
        "Itens entregues que voltaram ao menos uma vez (devolução registrada) antes da entrega."
    ),
    "rework allowed": "volta como retrabalho",
    "on": "ligada",
    "off": "desligada",
    "{name} is over its WIP limit ({count}/{max})": "{name} passou do WIP ({count}/{max})",
    "Group {name} is over its WIP limit ({count}/{max})": (
        "O grupo {name} passou do WIP ({count}/{max})"
    ),
    "The flow of {name} is over its WIP limit ({count}/{max})": (
        "O fluxo de {name} passou do WIP ({count}/{max})"
    ),
    "{key} entered over the limit, moved by {name} — {title}": (
        "{key} entrou acima do limite, movido por {name} — {title}"
    ),
    # NGK-133: integração DevOps (linha do tempo, prontidão, regras, saída)
    "Pipeline {name} started": "Pipeline {name} começou",
    "Pipeline {name} passed": "Pipeline {name} passou",
    "Pipeline {name} failed": "Pipeline {name} falhou",
    "Opened {label}: {title}": "Abriu {label}: {title}",
    "Merged {label}: {title}": "Merge de {label}: {title}",
    "Closed {label}: {title}": "Fechou {label}: {title}",
    "Reviewed {label}: {title}": "Revisou {label}: {title}",
    "Branch {name}": "Ramo {name}",
    "Rolled back in {env}": "Rollback em {env}",
    "Deploy to {env} failed": "Deploy em {env} falhou",
    "Deployed to {env} ({version})": "Deploy em {env} ({version})",
    "Deployed to {env}": "Deploy em {env}",
    "{key} does not exist in this product": "{key} não existe neste produto",
    "{key} has not been accepted yet (it must reach {column})": (
        "{key} ainda não foi aceito (falta chegar em {column})"
    ),
    "{key} is blocked": "{key} está bloqueado",
    "{key} has a rework proposed": "{key} tem devolução proposta",
    "{key} has an open incident": "{key} tem incidente aberto",
    "Event {detail} points back to {column}": "O evento {detail} aponta de volta para {column}",
    "Ready to pull: {detail}": "Pronto para puxar: {detail}",
    "Moved when a slot opened (event rule)": "Movido quando abriu vaga (regra de evento)",
    "Moved by event {detail}": "Movido pelo evento {detail}",
    "Waiting for a slot in {column}: {detail}": "Esperando vaga em {column}: {detail}",
    "{key} moved to {column}": "{key} foi para {column}",
    "Test message from the Nagare: this subscription works": (
        "Mensagem de teste do Nagare: esta assinatura funciona"
    ),
    "{key} was committed": "{key} entrou no compromisso",
    "{key} went back to {column} (rework)": "{key} voltou para {column} (devolução)",
    "{key} was accepted": "{key} foi aceito",
    "{key} was delivered": "{key} foi entregue",
    "{key} changed": "{key} mudou",
    "WIP limit exceeded when {key} moved to {column}": (
        "WIP estourado quando {key} foi para {column}"
    ),
    "{key} is blocked: {reason}": "{key} está bloqueado: {reason}",
    "{key} is no longer blocked": "{key} não está mais bloqueado",
    # NGK-134 (F2 DevOps): onde o dev espera.
    "Pipeline": "Esteira",
    "Review": "Revisão",
    "Approval": "Aprovação",
    "Pipeline {name} is red": "Pipeline {name} vermelho",
    "PR #{number} waiting for review: {title}": "PR #{number} esperando revisão: {title}",
    "Approval pending: {name}": "Aprovação pendente: {name}",
    "Depends on {label}": "Depende de {label}",
    "Information only: the Nagare never fails a PR.": ("Só informa: o Nagare nunca reprova um PR."),
    "Card of another board": "Cartão de outro quadro",
    "PR of another repository": "PR de outro repositório",
    "Deploy": "Deploy",
    "Dependency map": "Mapa de dependências",
    "Cards waiting on another board, repository or deploy: open now or resolved in the period.": (
        "Cartões que dependem de outro quadro, repositório ou deploy: abertas agora ou "
        "resolvidas no período."
    ),
    "Board to board": "De quadro para quadro",
    "Open dependencies": "Dependências abertas",
    "No open dependency.": "Nenhuma dependência aberta.",
    "Depends on": "Depende de",
    "Resolved in the period": "Resolvidas no período",
    "Average wait": "Espera média",
    "Waiting": "Esperando",
    # NGK-135 (F3 DevOps): Delivery and DORA, REP-16, release notes
    "Discovery": "Descoberta",
    "Build": "Construção",
    "Waiting for publication": "Espera de publicação",
    "Validation": "Validação",
    # NGK-149: as fases do portfólio
    "Idea": "Ideia",
    "Building": "Construção",
    "Live": "No ar",
    "Evolution": "Evolução",
    "Closed": "Encerrado",
    "Release": "Liberação",
    "Elite": "Elite",
    "High": "Alto",
    "Medium": "Médio",
    "Low": "Baixo",
    "Deployment frequency": "Frequência de deploy",
    "Change lead time": "Lead time de mudança",
    "Change failure rate": "Taxa de falha de mudança",
    "Failed deployment recovery time": "Tempo de recuperação de deploy com falha",
    "Deployment rework rate": "Taxa de retrabalho de deploy",
    "DORA levels follow the State of DevOps report (2023/2024); deployment rework has "
    "no level yet. Below 8 observations a number is only an indication.": (
        "Os níveis DORA seguem o relatório State of DevOps (2023/2024); o retrabalho de "
        "deploy ainda não tem nível. Com menos de 8 observações, o número é só um indício."
    ),
    "Too few production deploys with cards to relate batch size and lead time.": (
        "Poucos deploys em produção com cartões para relacionar o lote e o lead time."
    ),
    "Bigger batches came with longer lead times (r = {r}): smaller, more frequent "
    "deploys should shorten the wait.": (
        "Lotes maiores vieram com lead times maiores (r = {r}): deploys menores e mais "
        "frequentes devem encurtar a espera."
    ),
    "Bigger batches came with shorter lead times (r = {r}): the batch is not what "
    "holds the work back here.": (
        "Lotes maiores vieram com lead times menores (r = {r}): aqui não é o lote que "
        "segura o trabalho."
    ),
    "Batch size and lead time barely move together (r = {r}, {n} deploys).": (
        "O tamanho do lote e o lead time quase não andam juntos (r = {r}, {n} deploys)."
    ),
    "Release notes — {title}": "Notas de versão — {title}",
    "{environment} · {date} · {count} cards": "{environment} · {date} · {count} cartões",
    "No card went in this deploy.": "Nenhum cartão foi neste deploy.",
    "success": "sucesso",
    "failure": "falha",
    "rolled back": "desfeito",
    "failed": "falhou",
    "End to end: from idea to production": "Ponta a ponta: da ideia à produção",
    "Batch and publication window": "Lote e janela de publicação",
    "Deploy is not release": "Deploy não é liberação",
    "Delivery and DORA": "Entrega e DORA",
    "The DORA metrics next to the flow: customer lead time from idea to production "
    "split by phase, the flow by card type, batch size and the publication window, "
    "deploy against release, and the production deploys.": (
        "As métricas DORA ao lado das de fluxo: o lead time do cliente da ideia à produção, "
        "dividido por fase, o fluxo por tipo de cartão, o tamanho do lote e a janela de "
        "publicação, o deploy contra a liberação e os deploys em produção."
    ),
    "DORA level: {level}": "Nível DORA: {level}",
    "{count} deploys in the period": "{count} deploys no período",
    "85th percentile: {days} days": "Percentil 85: {days} dias",
    "{failed} failed changes": "{failed} mudanças com falha",
    "Discovery (created → commitment), build (→ merge), waiting for publication "
    "(→ first deploy outside production), validation (→ production) and release "
    "(→ flag released). Without the event, the board's columns mark the boundary.": (
        "Descoberta (criação → compromisso), construção (→ merge), espera de publicação "
        "(→ primeiro deploy fora da produção), validação (→ produção) e liberação "
        "(→ flag liberada). Sem o evento, as colunas do quadro marcam a fronteira."
    ),
    "A flag served on to everyone or to a targeted audience in production; a partial "
    "rollout is only shown on the card.": (
        "Uma flag ligada para todos ou para um público-alvo em produção; o rollout parcial "
        "só aparece no cartão."
    ),
    "DORA metrics": "Métricas DORA",
    "Flow by card type": "Fluxo por tipo de cartão",
    "Production deploys": "Deploys em produção",
    "No environment of the product has the production mark: the DORA metrics need one "
    "(Administration › DevOps › Environments).": (
        "Nenhum ambiente do produto tem a marca de produção, e as métricas DORA precisam "
        "dela (Administração › DevOps › Ambientes)."
    ),
    "Production deploys that carried a card of the board: frequency, change lead "
    "time (first commit → production), change failure rate, recovery time and "
    "deployment rework.": (
        "Deploys em produção que levaram um cartão do quadro: frequência, lead time de "
        "mudança (primeiro commit → produção), taxa de falha de mudança, tempo de "
        "recuperação e retrabalho de deploy."
    ),
    "{n} production deploys of the product carried no card and are not counted "
    "here (see the No card box).": (
        "{n} deploys em produção do produto não levaram cartão e não entram aqui (veja a "
        "caixa Sem cartão)."
    ),
    "Average days in each phase": "Dias em média em cada fase",
    "Batch × lead time": "Lote × lead time",
    "No production deploy with cards in this period.": (
        "Nenhum deploy em produção com cartões neste período."
    ),
    "Longest waits for publication": "Maiores esperas de publicação",
    "No feature flag released a card in this period.": (
        "Nenhuma feature flag liberou um cartão neste período."
    ),
    "Customer lead time (50th pct)": "Lead time do cliente (P50)",
    "Customer lead time (85th pct)": "Lead time do cliente (P85)",
    "Cards that reached the end": "Cartões que chegaram ao fim",
    "Of them, in production": "Desses, em produção",
    "Phase": "Fase",
    "50th pct": "P50",
    "85th pct": "P85",
    "Average": "Média",
    "Ended by an event": "Fechada por evento",
    "Production deploys with cards": "Deploys em produção com cartões",
    "Cards per deploy (50th pct)": "Cartões por deploy (P50)",
    "Waiting for publication (50th pct)": "Espera de publicação (P50)",
    "Version": "Versão",
    "Service": "Serviço",
    "Cards that reached production": "Cartões que chegaram à produção",
    "Their lead time (50th pct)": "O lead time deles (P50)",
    "Days in {column}": "Dias em {column}",
    "Cards released to the customers": "Cartões liberados aos clientes",
    "Deploy → release (50th pct)": "Deploy → liberação (P50)",
    "In production": "Em produção",
    "Released": "Liberado",
    "Days between": "Dias entre um e outro",
    "No production deploy in this period.": "Nenhum deploy em produção neste período.",
    "Type": "Tipo",
    "Rework": "Retrabalho",
    # NGK-136 (F4 DevOps): failure tied to its cause and security as demand
    "Incident ({severity}): {title}": "Incidente ({severity}): {title}",
    "Incident resolved: {title}": "Incidente resolvido: {title}",
    "Vulnerability ({severity}): {what}": "Vulnerabilidade ({severity}): {what}",
    "Vulnerability fixed: {what}": "Vulnerabilidade corrigida: {what}",
    "Vulnerability dismissed: {what}": "Vulnerabilidade descartada: {what}",
    "Incident: {title}": "Incidente: {title}",
    "Incident told by {tool}.": "Incidente avisado por {tool}.",
    "Severity: {severity}": "Severidade: {severity}",
    "Environment: {env}": "Ambiente: {env}",
    "Service: {service}": "Serviço: {service}",
    "Active deploy: {version} in {env} since {at}": "Deploy ativo: {version} em {env} desde {at}",
    "Incident resolved in {tool}: ready to deliver": (
        "Incidente resolvido em {tool}: pronto para entregar"
    ),
    # REP-16: a falha de mudanca por classe e tipo (NGK-136)
    "Group": "Grupo",
    "Deploys": "Deploys",
    "Failed": "Falharam",
    "Recovery (50th pct)": "Recuperação (P50)",
    "By card type": "Por tipo de cartão",
    "Incidents": "Incidentes",
    "Cause confirmed": "Causa confirmada",
    "Change failure by class and type": "Falha de mudança por classe e tipo",
    "Production deploys that failed, were rolled back, had a card sent back or had a "
    "production incident, per class of service and card type of the cards they carried.": (
        "Deploys de produção que falharam, foram desfeitos, tiveram um cartão devolvido ou um "
        "incidente em produção, por classe de serviço e tipo dos cartões que levaram."
    ),
    "critical": "crítica",
    "high": "alta",
    "medium": "média",
    "low": "baixa",
    "info": "informativa",
    "Vulnerability ({severity}): {what} in {where}": (
        "Vulnerabilidade ({severity}): {what} em {where}"
    ),
    "Found by {tool}.": "Achada por {tool}.",
    "Repository: {repo}": "Repositório: {repo}",
    "Package: {package}": "Pacote: {package}",
    "Fixed in: {version}": "Corrigida em: {version}",
    "File: {file}": "Arquivo: {file}",
    "Fix deadline: {days} days": "Prazo de correção: {days} dias",
    "Vulnerability fixed in {tool}: ready to deliver": (
        "Vulnerabilidade corrigida em {tool}: pronta para entregar"
    ),
    "Vulnerability dismissed in {tool}: ready to deliver": (
        "Vulnerabilidade descartada em {tool}: pronta para entregar"
    ),
    # NGK-137 (F5 DevOps, DVO-19): o aviso de piora do fluxo, no sino e no canal
    "Weekly throughput dropped": "A vazão semanal caiu",
    "The age of the work in progress rose": "A idade do trabalho em andamento subiu",
    "More work is arriving than leaving": "Está chegando mais trabalho do que saindo",
    "a point beyond the natural limit": "um ponto além do limite natural",
    "eight weeks in a row on the worse side": "oito semanas seguidas do lado pior",
    "three of four weeks near the limit": "três de quatro semanas perto do limite",
    "a jump from one week to the next above the limit": (
        "um salto de uma semana para a outra acima do limite"
    ),
    "{board}: {what}": "{board}: {what}",
    "Week of {week}: {value} ({rule}; centre {centre}).": (
        "Semana de {week}: {value} ({rule}; centro {centre})."
    ),
    "Where: {column}.": "Onde: {column}.",
    "Cards: {cards}.": "Cartões: {cards}.",
    # NGK-189 (IA6): o teto do mês da IA, no sino
    "The AI reached this month's cap and is off until next month": (
        "A IA chegou ao teto do mês e fica desligada até o mês que vem"
    ),
    "The AI used {pct}% of this month's cap": "A IA usou {pct}% do teto do mês",
    "Spent this month: US$ {usd} and {tokens} tokens.": (
        "Gasto no mês: US$ {usd} e {tokens} tokens."
    ),
    # NGK-193 a NGK-197: as notas da IA (o texto da IA vem no idioma de quem pediu)
    "Missing": "Falta",
    "Summary of {key}": "Resumo do {key}",
    "Stuck": "Travou",
    "Metrics": "Métricas",
    "Needs a decision": "Pede decisão",
    "Week of {board}: {start} to {end}": "Semana de {board}: {start} a {end}",
    "The week's summary of {board} is ready": "O resumo da semana de {board} está pronto",
    "Blockers of {board}: last {days} days": "Bloqueios de {board}: últimos {days} dias",
    "Open questions": "Perguntas abertas",
    "Suggested size": "Tamanho sugerido",
    "Refinement of {key}": "Refinamento do {key}",
    # NGK-198: o aviso sem a IA de um tipo de cartao envelhecendo
    "{board}: cards of type {type} are getting old": (
        "{board}: os cartões do tipo {type} estão envelhecendo"
    ),
    "Median age {value} days, above the SLE of {sle} days. Cards: {cards}.": (
        "Idade mediana de {value} dias, acima do SLE de {sle} dias. Cartões: {cards}."
    ),
    # NGK-188: a pagina de login e consentimento do MCP remoto
    "Connect to the Nagare": "Conectar ao Nagare",
    "{client} wants to use the Nagare as you.": "{client} quer usar o Nagare como você.",
    "It will read and change the boards with your role's permissions.": (
        "Ele vai ler e mudar os quadros com as permissões do seu papel."
    ),
    "Return address: {host}": "Endereço de volta: {host}",
    "You can revoke this access in Admin › IA › MCP remoto.": (
        "Você pode revogar este acesso em Admin › IA › MCP remoto."
    ),
    "E-mail": "E-mail",
    "Password": "Senha",
    "Allow": "Autorizar",
    "Cancel": "Cancelar",
    "The remote MCP of this Nagare is switched off.": "O MCP remoto deste Nagare está desligado.",
    "Email or password is incorrect.": "E-mail ou senha incorretos.",
    "This account cannot authorize applications.": "Esta conta não pode autorizar aplicativos.",
    "This application is not registered with the Nagare.": (
        "Este aplicativo não está registrado no Nagare."
    ),
    "The return address is not the one this application registered.": (
        "O endereço de volta não é o que este aplicativo registrou."
    ),
    # NGK-208 (19/12/2026): a trilha de mudança para auditoria (REP-17, NGK-137) e o aviso de
    # cadeia quebrada no sino, que ficaram fora do catálogo
    "Change trail for audit": "Trilha de mudança para auditoria",
    "Every change of the board from the commits to the incidents (approvals, pipeline, deploy "
    "with who, when and where, acceptance), per period or per deploy, from the append-only "
    "ledger chained by hash, checked when you open it.": (
        "Cada mudança do quadro, do commit aos incidentes (aprovações, esteira, deploy com "
        "quem, quando e onde, aceite), por período ou por deploy, a partir do livro só de "
        "acréscimo encadeado por hash, conferido ao abrir."
    ),
    "Commits": "Commits",
    "Merge": "Merge",
    "Acceptance": "Aceite",
    "Delivery": "Entrega",
    "Incident": "Incidente",
    "the content no longer matches its hash": "o conteúdo não bate mais com o hash",
    "it does not follow the entry before it": "não segue a entrada anterior",
    "an entry is missing": "falta uma entrada",
    "the end of the chain does not match its last entry": (
        "o fim da cadeia não bate com a última entrada"
    ),
    "{count} commits: {first}": "{count} commits: {first}",
    "Merged {what}": "Merge de {what}",
    "{version} ({result})": "{version} ({result})",
    "Moved to {column}": "Movido para {column}",
    "Sent back to {column}: {reason}": "Devolvido para {column}: {reason}",
    "{title}: change {state}": "{title}: mudança {state}",
    "{title} ({severity}, {state})": "{title} ({severity}, {state})",
    "Entries in the chain": "Entradas na cadeia",
    "Cards in the trail": "Cartões na trilha",
    "Chain checked now: whole, {count} entries, last hash {hash}.": (
        "Cadeia conferida agora: inteira, {count} entradas, último hash {hash}."
    ),
    "Chain broken at entry {seq}: {reason}.": "Cadeia quebrada na entrada {seq}: {reason}.",
    "{count} facts still to seal.": "{count} fatos ainda por selar.",
    "The chain": "A cadeia",
    "Every fact is written when it happens and sealed in a SHA-256 chain: editing, removing or "
    "reordering an entry shows here.": (
        "Cada fato é gravado quando acontece e selado numa cadeia SHA-256: editar, apagar ou "
        "reordenar uma entrada aparece aqui."
    ),
    "Change trail": "Trilha de mudança",
    "Step": "Etapa",
    "Who": "Quem",
    "What": "O quê",
    "Entry": "Entrada",
    "Hash": "Hash",
    "No change in this period.": "Nenhuma mudança neste período.",
    "Per card, from the commits to the incidents: approvals, merge, pipeline, deploy, "
    "acceptance and delivery.": (
        "Por cartão, do commit aos incidentes: aprovações, merge, esteira, deploy, aceite e "
        "entrega."
    ),
    "No deploy in this period.": "Nenhum deploy neste período.",
    "How to check it yourself": "Como conferir por conta própria",
    "The JSON export carries every ledger entry of these cards, with its hash: recompute them in "
    "order and compare.": (
        "A exportação em JSON traz cada entrada do livro destes cartões, com o seu hash: "
        "recalcule-as em ordem e compare."
    ),
    "The audit chain is broken": "A cadeia de auditoria está quebrada",
    "Entry {seq}: {reason}. Nothing was fixed; check the change trail.": (
        "Entrada {seq}: {reason}. Nada foi corrigido; confira a trilha de mudança."
    ),
}
