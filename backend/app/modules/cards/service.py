import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.core.money import split_amount
from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService, PostedLine
from app.modules.cards.domain import (
    CardInstallmentStatus,
    InvoiceStatus,
    cycle_for_date,
    installment_cycles,
    next_cycle,
    period_start_for,
)
from app.modules.cards.models import CardInstallment, CardPurchase, CreditCard, Invoice
from app.modules.cards.repository import (
    CardInstallmentRepository,
    CardPurchaseRepository,
    CreditCardRepository,
    InvoiceRepository,
)
from app.modules.transactions.repository import CategoryRepository


@dataclass(frozen=True)
class InstallmentDetail:
    installment: CardInstallment
    purchase_description: str
    purchase_date: date


@dataclass(frozen=True)
class CardOverview:
    card: CreditCard
    current_invoice: Invoice | None
    current_invoice_outstanding: Decimal
    available_limit: Decimal
    future_installments_total: Decimal
    next_invoice_total: Decimal


class CardService:
    def __init__(self, session: AsyncSession) -> None:
        self._db = session
        self._cards = CreditCardRepository(session)
        self._invoices = InvoiceRepository(session)
        self._purchases = CardPurchaseRepository(session)
        self._installments = CardInstallmentRepository(session)
        self._ledger = LedgerService(session)
        self._categories = CategoryRepository(session)

    async def create_card(
        self,
        user_id: uuid.UUID,
        name: str,
        credit_limit: Decimal,
        closing_day: int,
        due_day: int,
        liability_account_id: uuid.UUID,
    ) -> CreditCard:
        if not (1 <= closing_day <= 28) or not (1 <= due_day <= 28):
            raise ValidationAppError("Dia de fechamento e de vencimento devem estar entre 1 e 28.")

        # B3: sem isto, a tela (que hoje pré-seleciona a primeira conta de
        # QUALQUER tipo, normalmente "Carteira") conseguia vincular o
        # cartão a uma conta de ativo/receita/despesa — toda compra passava
        # a debitar essa conta na hora, e o passivo do cartão nunca saía de
        # zero.
        liability_account = await self._ledger.get_account(user_id, liability_account_id)
        if liability_account.type != AccountType.LIABILITY:
            raise ValidationAppError("O cartão exige uma conta do tipo passivo (ex.: 'Fatura do cartão').")

        card = CreditCard(
            user_id=user_id,
            liability_account_id=liability_account_id,
            name=name,
            credit_limit=credit_limit,
            closing_day=closing_day,
            due_day=due_day,
        )
        self._cards.add(card)
        await self._db.flush()
        return card

    async def get_card(self, user_id: uuid.UUID, card_id: uuid.UUID) -> CreditCard:
        card = await self._cards.get_by_id(card_id)
        if card is None:
            raise NotFoundError("Cartão não encontrado.")
        if card.user_id != user_id:
            raise ForbiddenError("Cartão não pertence ao usuário.")
        return card

    async def list_cards(self, user_id: uuid.UUID) -> list[CreditCard]:
        return await self._cards.list_for_user(user_id)

    async def get_card_for_update(self, user_id: uuid.UUID, card_id: uuid.UUID) -> CreditCard:
        """Mesma checagem de `get_card`, mas travando a linha (A2/A20) —
        usado em `update_card` para uma compra concorrente nunca criar uma
        fatura com o dia de fechamento ANTIGO depois que este método já
        recalculou as faturas em aberto para o dia NOVO (ou vice-versa)."""
        card = await self._cards.get_by_id_for_update(card_id)
        if card is None:
            raise NotFoundError("Cartão não encontrado.")
        if card.user_id != user_id:
            raise ForbiddenError("Cartão não pertence ao usuário.")
        return card

    async def update_card(
        self,
        user_id: uuid.UUID,
        card_id: uuid.UUID,
        name: str | None = None,
        credit_limit: Decimal | None = None,
        closing_day: int | None = None,
        due_day: int | None = None,
        is_active: bool | None = None,
    ) -> CreditCard:
        card = await self.get_card_for_update(user_id, card_id)
        effective_closing_day = closing_day if closing_day is not None else card.closing_day
        effective_due_day = due_day if due_day is not None else card.due_day
        if not (1 <= effective_closing_day <= 28) or not (1 <= effective_due_day <= 28):
            raise ValidationAppError("Dia de fechamento e de vencimento devem estar entre 1 e 28.")

        # A20: mudar o dia de fechamento/vencimento só grava os novos dias no
        # cartão — compras NOVAS passam a cair em ciclos calculados com a
        # regra nova, mas as faturas que já existem (criadas com a regra
        # velha) continuavam com seu `closing_date`/`due_date` antigo. Duas
        # faturas do "mesmo período" (uma com cada regra) acabavam abertas ao
        # mesmo tempo. Por isso, antes de trocar os dias, recalcula em
        # cadeia (preservando a ordem dos ciclos) toda fatura que ainda não
        # fechou — incluindo as de ciclos futuros, criadas de antemão por
        # compras parceladas.
        days_changed = effective_closing_day != card.closing_day or effective_due_day != card.due_day
        if days_changed:
            await self._realign_open_invoices_to_new_billing_days(card, effective_closing_day, effective_due_day)

        if name is not None:
            card.name = name
        if credit_limit is not None:
            card.credit_limit = credit_limit
        card.closing_day = effective_closing_day
        card.due_day = effective_due_day
        if is_active is not None:
            card.is_active = is_active

        await self._db.flush()
        return card

    async def _realign_open_invoices_to_new_billing_days(
        self, card: CreditCard, new_closing_day: int, new_due_day: int
    ) -> None:
        today = date.today()
        not_yet_closed = [
            invoice
            for invoice in await self._invoices.list_for_card(card.id)
            if invoice.status == InvoiceStatus.OPEN and invoice.closing_date >= today
        ]
        not_yet_closed.sort(key=lambda invoice: invoice.closing_date)

        new_cycle = None
        for invoice in not_yet_closed:
            new_cycle = (
                cycle_for_date(invoice.period_start, new_closing_day, new_due_day)
                if new_cycle is None
                else next_cycle(new_cycle, new_closing_day, new_due_day)
            )
            invoice.period_start = period_start_for(new_cycle.closing_date, new_closing_day)
            invoice.closing_date = new_cycle.closing_date
            invoice.due_date = new_cycle.due_date
            for installment in await self._installments.list_for_invoice(invoice.id):
                if installment.status == CardInstallmentStatus.PENDING:
                    installment.due_date = new_cycle.due_date
        if not_yet_closed:
            # Evita violar a constraint única (card_id, closing_date) se
            # alguma fatura recalculada cair exatamente na mesma data de
            # fechamento de uma fatura JÁ fechada/paga deste cartão — força
            # as atualizações acima a serem enviadas antes de qualquer
            # outra leitura/escrita usar essa tabela na mesma transação.
            await self._db.flush()

    async def delete_card(self, user_id: uuid.UUID, card_id: uuid.UUID) -> None:
        card = await self.get_card(user_id, card_id)
        if await self._cards.has_any_purchase(card_id):
            raise ConflictError(
                "Este cartão já tem compras registradas e não pode ser excluído. Arquive-o em vez de excluir."
            )
        await self._cards.delete(card)
        await self._db.flush()

    async def available_limit(self, user_id: uuid.UUID, card_id: uuid.UUID) -> Decimal:
        card = await self.get_card(user_id, card_id)
        committed = await self._installments.sum_pending_amount_for_card(card.id)
        return card.credit_limit - committed

    async def _get_or_create_invoice(self, card: CreditCard, closing_date: date, due_date: date) -> Invoice:
        invoice = await self._invoices.get_by_card_and_closing_date(card.id, closing_date)
        if invoice is not None:
            if invoice.status == InvoiceStatus.PAID:
                # Uma compra nova pode cair num ciclo cuja fatura já foi
                # paga (ex.: usuário paga a fatura aberta antes do
                # fechamento e compra de novo no mesmo ciclo). Sem reabrir,
                # a parcela pendente fica dentro de uma fatura "paga" que
                # nenhuma tela trata como atual — o limite comprometido
                # nunca mais aparece como fatura a pagar, e `mark_invoice_paid`
                # recusa pagar de novo com "Fatura já paga.".
                invoice.status = InvoiceStatus.OPEN
                await self._db.flush()
            return invoice

        invoice = Invoice(
            card_id=card.id,
            period_start=period_start_for(closing_date, card.closing_day),
            closing_date=closing_date,
            due_date=due_date,
            status=InvoiceStatus.OPEN,
        )
        self._invoices.add(invoice)
        await self._db.flush()
        return invoice

    async def register_purchase(
        self,
        user_id: uuid.UUID,
        card_id: uuid.UUID,
        description: str,
        purchase_date: date,
        total_amount: Decimal,
        expense_account_id: uuid.UUID,
        installments_count: int = 1,
        currency: str = "BRL",
        category_id: uuid.UUID | None = None,
    ) -> CardPurchase:
        # A2: trava o cartão ANTES de checar o limite disponível — sem isto,
        # N compras concorrentes liam o mesmo limite disponível antes de
        # qualquer uma debitar e todas passavam (limite ficava negativo). A
        # trava também serializa a criação da fatura do ciclo (ver
        # _get_or_create_invoice) contra a mesma corrida.
        card = await self._cards.get_by_id_for_update(card_id)
        if card is None:
            raise NotFoundError("Cartão não encontrado.")
        if card.user_id != user_id:
            raise ForbiddenError("Cartão não pertence ao usuário.")
        # U13: um cartão arquivado continuava aceitando compras novas — a
        # tela só "esconde" cartões arquivados em alguns lugares, não
        # impede escrever neles.
        if not card.is_active:
            raise ValidationAppError("Este cartão está arquivado e não aceita novas compras.")
        if installments_count <= 0:
            raise ValidationAppError("Número de parcelas deve ser positivo.")

        # BL-06: sem categoria, uma compra de cartão nunca contava no
        # orçamento da categoria (orçamento lia só a tabela `transactions`,
        # que uma compra de cartão nunca cria — ver LedgerService.
        # sum_income_or_expense_by_category).
        if category_id is not None:
            category = await self._categories.get_by_id(category_id)
            if category is None:
                raise NotFoundError("Categoria não encontrada.")
            if category.user_id != user_id:
                raise ForbiddenError("Categoria não pertence ao usuário.")

        committed = await self._installments.sum_pending_amount_for_card(card.id)
        available = card.credit_limit - committed
        if total_amount > available:
            raise ValidationAppError("Limite disponível insuficiente para esta compra.")

        # Despesa e passivo são reconhecidos integralmente na compra; o pagamento da
        # fatura (módulo Payments) reduz caixa e passivo sem duplicar a despesa.
        entry = await self._ledger.post_entry(
            user_id,
            description,
            purchase_date,
            lines=[
                PostedLine(expense_account_id, total_amount, currency),
                PostedLine(card.liability_account_id, -total_amount, currency),
            ],
            category_id=category_id,
        )

        purchase = CardPurchase(
            card_id=card.id,
            expense_account_id=expense_account_id,
            journal_entry_id=entry.id,
            description=description,
            purchase_date=purchase_date,
            total_amount=total_amount,
            category_id=category_id,
        )
        self._purchases.add(purchase)
        await self._db.flush()

        cycles = installment_cycles(purchase_date, card.closing_day, card.due_day, installments_count)
        amounts = split_amount(total_amount, installments_count)

        for index, (cycle, amount) in enumerate(zip(cycles, amounts, strict=True)):
            invoice = await self._get_or_create_invoice(card, cycle.closing_date, cycle.due_date)
            installment = CardInstallment(
                purchase_id=purchase.id,
                invoice_id=invoice.id,
                installment_number=index + 1,
                amount=amount,
                due_date=cycle.due_date,
            )
            self._installments.add(installment)

        await self._db.flush()
        return purchase

    async def get_purchase(self, user_id: uuid.UUID, purchase_id: uuid.UUID) -> CardPurchase:
        purchase = await self._purchases.get_by_id(purchase_id)
        if purchase is None:
            raise NotFoundError("Compra não encontrada.")
        card = await self._cards.get_by_id(purchase.card_id)
        if card is None or card.user_id != user_id:
            raise ForbiddenError("Compra não pertence ao usuário.")
        return purchase

    async def reverse_purchase(self, user_id: uuid.UUID, purchase_id: uuid.UUID) -> CardPurchase:
        purchase = await self.get_purchase(user_id, purchase_id)
        if purchase.is_reversed:
            raise ValidationAppError("Compra já estornada.")

        installments = await self._installments.list_for_purchase(purchase.id)
        if any(i.status == CardInstallmentStatus.PAID for i in installments):
            raise ValidationAppError("Não é possível estornar uma compra com parcelas já pagas.")

        # `reverse_entry_for_module`, não `reverse_entry`: este lançamento
        # tem dono (esta compra) — ver A19.
        await self._ledger.reverse_entry_for_module(user_id, purchase.journal_entry_id)

        for installment in installments:
            installment.status = CardInstallmentStatus.CANCELED

        purchase.is_reversed = True
        await self._db.flush()
        return purchase

    async def get_invoice(self, user_id: uuid.UUID, invoice_id: uuid.UUID) -> Invoice:
        invoice = await self._invoices.get_by_id(invoice_id)
        if invoice is None:
            raise NotFoundError("Fatura não encontrada.")
        card = await self._cards.get_by_id(invoice.card_id)
        if card is None or card.user_id != user_id:
            raise ForbiddenError("Fatura não pertence ao usuário.")
        return invoice

    async def get_invoice_for_update(self, user_id: uuid.UUID, invoice_id: uuid.UUID) -> Invoice:
        """Mesma checagem de `get_invoice`, mas travando a linha (A2) — usado
        ao resolver o pagamento de uma fatura, para duas tentativas de pagar
        a mesma fatura ao mesmo tempo não passarem as duas."""
        invoice = await self._invoices.get_by_id_for_update(invoice_id)
        if invoice is None:
            raise NotFoundError("Fatura não encontrada.")
        card = await self._cards.get_by_id(invoice.card_id)
        if card is None or card.user_id != user_id:
            raise ForbiddenError("Fatura não pertence ao usuário.")
        return invoice

    async def list_invoices(self, user_id: uuid.UUID, card_id: uuid.UUID) -> list[Invoice]:
        await self.get_card(user_id, card_id)
        return await self._invoices.list_for_card(card_id)

    async def list_pending_invoices_due_by(
        self, user_id: uuid.UUID, horizon: date
    ) -> list[tuple[Invoice, str, Decimal]]:
        return await self._installments.list_pending_invoices_for_user(user_id, horizon)

    async def mark_invoice_paid(self, user_id: uuid.UUID, invoice_id: uuid.UUID, payment_id: uuid.UUID) -> Invoice:
        """Chamado pelo módulo Payments após a liquidação; não exposto como rota própria."""
        invoice = await self.get_invoice(user_id, invoice_id)
        if invoice.status == InvoiceStatus.PAID:
            raise ValidationAppError("Fatura já paga.")

        invoice.status = InvoiceStatus.PAID
        for installment in await self._installments.list_for_invoice(invoice.id):
            if installment.status == CardInstallmentStatus.PENDING:
                installment.status = CardInstallmentStatus.PAID
                # BL-04: guarda qual pagamento quitou esta parcela — ver
                # revert_invoice_payment, chamado ao estornar o pagamento.
                # Sem o vínculo, uma fatura reaberta por uma compra nova
                # (ver _get_or_create_invoice) e paga de novo não teria
                # como distinguir as parcelas quitadas por ESTE pagamento
                # das quitadas por um pagamento anterior já válido.
                installment.paid_by_payment_id = payment_id

        await self._db.flush()
        return invoice

    async def revert_invoice_payment(self, user_id: uuid.UUID, invoice_id: uuid.UUID, payment_id: uuid.UUID) -> Invoice:
        """Chamado por PaymentService.reverse_payment ao desfazer um
        pagamento. Não exposto como rota própria."""
        invoice, _ = await self.get_card_for_invoice_for_update(user_id, invoice_id)
        installments = await self._installments.list_for_invoice(invoice.id)
        reverted = [i for i in installments if i.paid_by_payment_id == payment_id]
        if not reverted:
            raise ValidationAppError("Nenhuma parcela desta fatura foi paga por este pagamento.")

        for installment in reverted:
            installment.status = CardInstallmentStatus.PENDING
            installment.paid_by_payment_id = None
        if invoice.status == InvoiceStatus.PAID:
            invoice.status = InvoiceStatus.OPEN

        await self._db.flush()
        return invoice

    async def invoice_outstanding_amount(self, user_id: uuid.UUID, invoice_id: uuid.UUID) -> Decimal:
        invoice = await self.get_invoice(user_id, invoice_id)
        return await self.outstanding_amount_for(invoice)

    async def outstanding_amount_for(self, invoice: Invoice) -> Decimal:
        """Mesmo cálculo de `invoice_outstanding_amount`, mas a partir de um
        `Invoice` já carregado (e, no caminho de pagamento, já travado via
        `get_card_for_invoice_for_update`) — evita um segundo SELECT sem
        trava no meio de uma seção que precisa ficar consistente (A2)."""
        installments = await self._installments.list_for_invoice(invoice.id)
        return sum(
            (i.amount for i in installments if i.status == CardInstallmentStatus.PENDING), Decimal("0")
        )

    async def get_card_for_invoice(self, user_id: uuid.UUID, invoice_id: uuid.UUID) -> tuple[Invoice, CreditCard]:
        invoice = await self.get_invoice(user_id, invoice_id)
        card = await self._cards.get_by_id(invoice.card_id)
        return invoice, card

    async def get_card_for_invoice_for_update(
        self, user_id: uuid.UUID, invoice_id: uuid.UUID
    ) -> tuple[Invoice, CreditCard]:
        """Mesma checagem de `get_card_for_invoice`, mas travando a fatura
        (A2) — usado ao resolver o pagamento de uma fatura."""
        invoice = await self.get_invoice_for_update(user_id, invoice_id)
        card = await self._cards.get_by_id(invoice.card_id)
        return invoice, card

    async def list_invoice_installments(
        self, user_id: uuid.UUID, invoice_id: uuid.UUID
    ) -> list[InstallmentDetail]:
        invoice = await self.get_invoice(user_id, invoice_id)
        installments = await self._installments.list_for_invoice(invoice.id)

        details = []
        for installment in installments:
            purchase = await self._purchases.get_by_id(installment.purchase_id)
            details.append(
                InstallmentDetail(
                    installment=installment,
                    purchase_description=purchase.description if purchase else "",
                    purchase_date=purchase.purchase_date if purchase else invoice.period_start,
                )
            )
        return details

    async def get_card_overview(self, user_id: uuid.UUID, card_id: uuid.UUID) -> CardOverview:
        card = await self.get_card(user_id, card_id)
        invoices = await self._invoices.list_for_card(card_id)
        open_invoices = [i for i in invoices if i.status != InvoiceStatus.PAID]
        open_invoices.sort(key=lambda i: i.closing_date)

        # A4: estornar a única compra de uma fatura zera seu saldo mas não
        # a marca como PAID (nada foi pago) — sem este filtro, ela
        # continuava sendo "a fatura atual" para sempre (está "aberta" e é
        # a mais antiga), escondendo as faturas seguintes, que de fato têm
        # saldo, atrás de uma fatura de R$ 0 que ninguém precisa pagar.
        outstanding_by_invoice = {
            invoice.id: await self.invoice_outstanding_amount(user_id, invoice.id) for invoice in open_invoices
        }
        payable_invoices = [invoice for invoice in open_invoices if outstanding_by_invoice[invoice.id] > 0]

        current_invoice = payable_invoices[0] if payable_invoices else None
        current_outstanding = outstanding_by_invoice[current_invoice.id] if current_invoice is not None else Decimal("0")
        next_invoice = payable_invoices[1] if len(payable_invoices) > 1 else None
        next_invoice_total = outstanding_by_invoice[next_invoice.id] if next_invoice is not None else Decimal("0")

        committed = await self._installments.sum_pending_amount_for_card(card.id)
        available = card.credit_limit - committed
        future_total = committed - current_outstanding

        return CardOverview(
            card=card,
            current_invoice=current_invoice,
            current_invoice_outstanding=current_outstanding,
            available_limit=available,
            future_installments_total=future_total,
            next_invoice_total=next_invoice_total,
        )
