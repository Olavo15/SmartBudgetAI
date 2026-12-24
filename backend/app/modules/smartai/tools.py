import logging
import uuid
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Any, Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger("app.smartai")

from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.behavior.service import BehaviorService
from app.modules.cards.service import CardService
from app.modules.categorization.service import CategorizationService
from app.modules.debts.domain import InstallmentStatus
from app.modules.debts.service import DebtService
from app.modules.knowledge.service import KnowledgeService
from app.modules.memory.service import MemoryService
from app.modules.planning.domain import first_day_of_month
from app.modules.planning.service import PlanningService
from app.modules.predictions.service import PredictionService
from app.modules.reports.service import DashboardService
from app.modules.transactions.domain import TransactionKind
from app.modules.transactions.service import TransactionService


def _json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date,)):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    return value


async def _consultar_saldos(user_id: uuid.UUID, session: AsyncSession, **_: Any) -> dict:
    ledger = LedgerService(session)
    accounts = await ledger.list_accounts(user_id)
    # A16: uma única consulta agregada para o saldo de todas as contas, em
    # vez de uma consulta de saldo por conta.
    balances = await ledger.get_balances(user_id)
    items = []
    for account in accounts:
        if account.type not in (AccountType.ASSET, AccountType.LIABILITY):
            continue
        items.append(
            {
                "nome": account.name,
                "tipo": "ativo" if account.type == AccountType.ASSET else "passivo",
                "saldo": balances.get(account.id, Decimal("0")),
                "moeda": account.currency,
            }
        )
    return {"contas": items}


async def _consultar_despesas_mes(user_id: uuid.UUID, session: AsyncSession, **_: Any) -> dict:
    transactions = TransactionService(session)
    today = date.today()
    month_start = first_day_of_month(today)
    from app.modules.planning.domain import next_month

    month_end = next_month(month_start)
    total = await transactions.monthly_amount(user_id, TransactionKind.EXPENSE, month_start, month_end)

    # A16: uma única consulta agregada por categoria, em vez de uma
    # consulta de total por categoria do usuário.
    totals_by_category = await transactions.monthly_amounts_by_category(
        user_id, TransactionKind.EXPENSE, month_start, month_end
    )
    categorias = []
    for category in await transactions.list_categories(user_id):
        amount = totals_by_category.get(category.id, Decimal("0"))
        if amount > 0:
            categorias.append({"categoria": category.name, "valor": amount})

    return {"mes": month_start, "total_despesas": total, "por_categoria": categorias}


async def _consultar_dividas(user_id: uuid.UUID, session: AsyncSession, **_: Any) -> dict:
    debts = DebtService(session)
    items = []
    for debt in await debts.list_debts(user_id):
        # Nota: ainda uma consulta de parcelas por dívida — listar o saldo
        # devedor e o progresso de parcelas por dívida individualmente é
        # inerente ao formato da resposta (uma dívida pode ter dezenas de
        # parcelas, não compensa trazer todas de uma vez para todas as
        # dívidas quando só o agregado por dívida importa aqui).
        installments = await debts.list_installments(user_id, debt.id)
        pending = [i for i in installments if i.status == InstallmentStatus.PENDING]
        saldo_devedor = sum((i.principal_component + i.interest_component for i in pending), Decimal("0"))
        items.append(
            {
                "nome": debt.name,
                "status": debt.status,
                "saldo_devedor": saldo_devedor,
                "parcelas_pagas": len(installments) - len(pending),
                "parcelas_totais": len(installments),
            }
        )
    return {"dividas": items}


async def _consultar_faturas(user_id: uuid.UUID, session: AsyncSession, **_: Any) -> dict:
    cards = CardService(session)
    items = []
    # A16: mesma consulta agregada usada pelo painel e pelas notificações
    # (ver DashboardService._open_invoices_summary) em vez de "cartões ×
    # faturas × 2" consultas (uma listagem de fatura por cartão, mais uma
    # para o valor em aberto de cada fatura).
    for invoice, card_name, outstanding in await cards.list_pending_invoices_due_by(user_id, date(9999, 12, 31)):
        if outstanding <= 0:
            continue
        items.append(
            {
                "cartao": card_name,
                "valor": outstanding,
                "vencimento": invoice.due_date,
                "fechamento": invoice.closing_date,
            }
        )
    return {"faturas_abertas": items}


async def _consultar_proximos_vencimentos(user_id: uuid.UUID, session: AsyncSession, **_: Any) -> dict:
    dashboard = DashboardService(session)
    data = await dashboard.build_dashboard(user_id, horizon_days=30)
    items = [
        {
            "nome": item.name,
            "valor": item.amount,
            "vencimento": item.due_date,
            "atrasado": item.is_overdue,
        }
        for item in data.upcoming
    ]
    return {"proximos_vencimentos": items, "quantidade_atrasada": data.overdue_count}


async def _consultar_orcamento_mes(user_id: uuid.UUID, session: AsyncSession, **_: Any) -> dict:
    planning = PlanningService(session)
    summary = await planning.get_month_summary(user_id, date.today())
    return {
        "mes": summary.month,
        "orcado": summary.budgeted_total,
        "gasto": summary.spent_total,
        "disponivel": summary.budgeted_total - summary.spent_total,
        "categorias": [
            {
                "categoria": c.category_name,
                "orcado": c.budget.budgeted_amount,
                "gasto": c.spent,
                "status": c.status,
            }
            for c in summary.categories
        ],
    }


async def _prever_proximo_mes(user_id: uuid.UUID, session: AsyncSession, **_: Any) -> dict:
    predictions = PredictionService(session)
    forecast = await predictions.forecast_next_month(user_id)

    def _point(point: Any) -> dict | None:
        if point is None:
            return None
        return {"esperado": point.expected, "minimo": point.lower, "maximo": point.upper}

    return {
        "mes_previsto": forecast.horizon_month,
        "baseado_em_meses": forecast.basis_months,
        "historico_insuficiente": forecast.insufficient_history,
        "receita_prevista": _point(forecast.income),
        "despesa_prevista": _point(forecast.expense),
        "patrimonio_previsto": _point(forecast.projected_net_worth),
    }


async def _consultar_habitos_consumo(user_id: uuid.UUID, session: AsyncSession, **_: Any) -> dict:
    behavior = BehaviorService(session)
    habits = await behavior.category_habits(user_id)
    recurring = await behavior.detect_recurring_expenses(user_id)

    return {
        "habitos_por_categoria": [
            {
                "categoria": h.category_name,
                "media_mensal": h.average_amount,
                "gasto_mes_atual": h.current_month_amount,
                "tendencia": h.trend,
            }
            for h in habits
        ],
        "recorrencias_detectadas": [
            {
                "descricao": r.description,
                "categoria": r.category_name,
                "ocorrencias": r.occurrences,
                "valor_medio": r.average_amount,
                "dia_tipico_do_mes": r.typical_day_of_month,
            }
            for r in recurring
        ],
    }


async def _sugerir_categoria_transacao(
    user_id: uuid.UUID, session: AsyncSession, descricao: str = "", **_: Any
) -> dict:
    if not descricao:
        return {"sugestao": None}

    categorization = CategorizationService(session)
    suggestion = await categorization.suggest(user_id, descricao)
    if suggestion is None:
        return {"sugestao": None}
    return {
        "sugestao": {
            "categoria": suggestion.category_name,
            "confianca": suggestion.confidence,
        }
    }


async def _consultar_memoria(user_id: uuid.UUID, session: AsyncSession, **_: Any) -> dict:
    memory = MemoryService(session)
    facts = await memory.list_facts(user_id)
    return {"fatos": [{"tipo": f.kind, "chave": f.key, "valor": f.value} for f in facts]}


async def _consultar_indicadores_economicos(user_id: uuid.UUID, session: AsyncSession, **_: Any) -> dict:
    knowledge = KnowledgeService(session)
    points = await knowledge.latest_indicators()
    return {
        "indicadores": [
            {
                "nome": p.series_name,
                "valor": p.value,
                "unidade": p.unit,
                "data_referencia": p.reference_date,
                "fonte": "Banco Central do Brasil (SGS)",
            }
            for p in points
        ]
    }


async def _pesquisar_conhecimento_financeiro(
    user_id: uuid.UUID, session: AsyncSession, consulta: str = "", **_: Any
) -> dict:
    if not consulta:
        return {"resultados": []}
    knowledge = KnowledgeService(session)
    results = await knowledge.search(consulta, limit=3)
    return {
        "resultados": [
            {
                "conteudo": r.content,
                "fonte": r.source,
                "url": r.url,
                "data_publicacao": r.published_at,
            }
            for r in results
        ]
    }


ToolHandler = Callable[..., Awaitable[dict]]

TOOL_HANDLERS: dict[str, ToolHandler] = {
    "consultar_saldos": _consultar_saldos,
    "consultar_despesas_mes": _consultar_despesas_mes,
    "consultar_dividas": _consultar_dividas,
    "consultar_faturas": _consultar_faturas,
    "consultar_proximos_vencimentos": _consultar_proximos_vencimentos,
    "consultar_orcamento_mes": _consultar_orcamento_mes,
    "prever_proximo_mes": _prever_proximo_mes,
    "consultar_habitos_consumo": _consultar_habitos_consumo,
    "sugerir_categoria_transacao": _sugerir_categoria_transacao,
    "consultar_memoria": _consultar_memoria,
    "consultar_indicadores_economicos": _consultar_indicadores_economicos,
    "pesquisar_conhecimento_financeiro": _pesquisar_conhecimento_financeiro,
}

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "consultar_saldos",
            "description": "Consulta o saldo atual de todas as contas financeiras do usuário.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "consultar_despesas_mes",
            "description": "Consulta o total de despesas do mês atual, com detalhamento por categoria.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "consultar_dividas",
            "description": "Consulta as dívidas e empréstimos do usuário, com saldo devedor e parcelas.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "consultar_faturas",
            "description": "Consulta as faturas de cartão de crédito em aberto do usuário.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "consultar_proximos_vencimentos",
            "description": "Consulta obrigações, parcelas e faturas que vencem nos próximos 30 dias.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "consultar_orcamento_mes",
            "description": "Consulta o orçamento do mês atual: valor orçado, gasto e disponível por categoria.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "prever_proximo_mes",
            "description": (
                "Projeta receita, despesa e patrimônio do próximo mês com base na média móvel dos últimos "
                "meses, incluindo faixa de incerteza. É uma estimativa estatística simples (baseline), não "
                "uma garantia."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "consultar_habitos_consumo",
            "description": (
                "Consulta hábitos de consumo do usuário: tendência de gasto por categoria e despesas "
                "recorrentes detectadas (ex.: assinaturas), com base em contagens e médias reais."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "sugerir_categoria_transacao",
            "description": "Sugere uma categoria para uma transação com base na descrição, usando aprendizado incremental sobre categorizações anteriores do usuário.",
            "parameters": {
                "type": "object",
                "properties": {
                    "descricao": {"type": "string", "description": "Descrição da transação a categorizar."}
                },
                "required": ["descricao"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "consultar_memoria",
            "description": "Consulta preferências e fatos que o usuário pediu para serem lembrados.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "consultar_indicadores_economicos",
            "description": (
                "Consulta os indicadores econômicos reais mais recentes do Banco Central do Brasil "
                "(Selic, IPCA, CDI, dólar), com data de referência e fonte."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "pesquisar_conhecimento_financeiro",
            "description": (
                "Pesquisa trechos reais e rastreáveis sobre indicadores econômicos (com fonte e data) "
                "relevantes para uma pergunta financeira geral do usuário."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "consulta": {"type": "string", "description": "Termo ou pergunta a pesquisar."}
                },
                "required": ["consulta"],
            },
        },
    },
]


async def execute_tool(
    name: str, arguments: dict[str, Any], user_id: uuid.UUID, session: AsyncSession
) -> dict[str, Any]:
    handler = TOOL_HANDLERS.get(name)
    if handler is None:
        return {"erro": f"Ferramenta desconhecida: {name}"}
    try:
        # A14: `begin_nested()` (SAVEPOINT) isola a falha de UMA ferramenta
        # — sem isso, um erro do banco (ex.: violação de constraint) deixa
        # a transação inteira "abortada" no Postgres; toda consulta
        # SEGUINTE na mesma transação (a próxima ferramenta, ou salvar a
        # resposta do assistente ao final) também falhava, em cascata, só
        # por causa de uma ferramenta.
        async with session.begin_nested():
            result = await handler(user_id=user_id, session=session, **arguments)
    except Exception:
        # Uma falha numa ferramenta (rede, validação, dado inesperado) não
        # pode derrubar a conversa inteira nem vazar o texto cru da exceção
        # pro modelo (pode conter nomes de coluna/tabela ou outro detalhe
        # interno, que o modelo poderia repetir de volta ao usuário) — loga
        # o erro de verdade só no servidor e devolve uma mensagem genérica
        # como resultado da ferramenta. O laço de tool-calling em
        # `orchestrator.py` continua, e o modelo pode responder algo ao
        # usuário em vez de a requisição inteira falhar com 500.
        logger.exception("Falha ao executar a ferramenta SmartAI '%s'", name)
        return {"erro": f"Não foi possível executar '{name}' no momento."}
    return _json_safe(result)
