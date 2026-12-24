import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.cards.domain import CardInstallmentStatus, InvoiceStatus
from app.modules.cards.models import CardInstallment, CardPurchase, CreditCard, Invoice


class CreditCardRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, card: CreditCard) -> None:
        self._session.add(card)

    async def get_by_id(self, card_id: uuid.UUID) -> CreditCard | None:
        result = await self._session.execute(select(CreditCard).where(CreditCard.id == card_id))
        return result.scalar_one_or_none()

    async def get_by_id_for_update(self, card_id: uuid.UUID) -> CreditCard | None:
        """A2: trava o cartão pela duração de `register_purchase` — sem
        isto, N compras concorrentes liam o MESMO limite disponível antes
        de qualquer uma debitar, todas passavam, e o limite ficava negativo.
        Travar o cartão também serializa a criação da fatura do ciclo (ver
        CardService._get_or_create_invoice): a segunda compra concorrente só
        continua depois que a primeira confirma, e por essa hora a fatura já
        existe — sem isso, as duas tentavam criar a mesma fatura ao mesmo
        tempo e uma delas estourava a constraint única."""
        result = await self._session.execute(
            select(CreditCard).where(CreditCard.id == card_id).with_for_update()
        )
        return result.scalar_one_or_none()

    async def list_for_user(self, user_id: uuid.UUID) -> list[CreditCard]:
        result = await self._session.execute(
            select(CreditCard).where(CreditCard.user_id == user_id).order_by(CreditCard.created_at)
        )
        return list(result.scalars().all())

    async def delete(self, card: CreditCard) -> None:
        await self._session.delete(card)

    async def has_any_purchase(self, card_id: uuid.UUID) -> bool:
        result = await self._session.execute(
            select(CardPurchase.id).where(CardPurchase.card_id == card_id).limit(1)
        )
        return result.scalar_one_or_none() is not None


class InvoiceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, invoice: Invoice) -> None:
        self._session.add(invoice)

    async def get_by_id(self, invoice_id: uuid.UUID) -> Invoice | None:
        result = await self._session.execute(select(Invoice).where(Invoice.id == invoice_id))
        return result.scalar_one_or_none()

    async def get_by_id_for_update(self, invoice_id: uuid.UUID) -> Invoice | None:
        """A2: trava a linha — usado ao resolver o pagamento de uma fatura
        (ver PaymentService._resolve_target_lines), mesmo raciocínio de
        ObligationRepository.get_by_id_for_update."""
        result = await self._session.execute(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
        return result.scalar_one_or_none()

    async def get_by_card_and_closing_date(
        self, card_id: uuid.UUID, closing_date: date
    ) -> Invoice | None:
        result = await self._session.execute(
            select(Invoice).where(Invoice.card_id == card_id, Invoice.closing_date == closing_date)
        )
        return result.scalar_one_or_none()

    async def list_for_card(self, card_id: uuid.UUID) -> list[Invoice]:
        result = await self._session.execute(
            select(Invoice).where(Invoice.card_id == card_id).order_by(Invoice.closing_date)
        )
        return list(result.scalars().all())


class CardPurchaseRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, purchase: CardPurchase) -> None:
        self._session.add(purchase)

    async def get_by_id(self, purchase_id: uuid.UUID) -> CardPurchase | None:
        result = await self._session.execute(select(CardPurchase).where(CardPurchase.id == purchase_id))
        return result.scalar_one_or_none()


class CardInstallmentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, installment: CardInstallment) -> None:
        self._session.add(installment)

    async def get_by_id(self, installment_id: uuid.UUID) -> CardInstallment | None:
        result = await self._session.execute(
            select(CardInstallment).where(CardInstallment.id == installment_id)
        )
        return result.scalar_one_or_none()

    async def list_for_purchase(self, purchase_id: uuid.UUID) -> list[CardInstallment]:
        result = await self._session.execute(
            select(CardInstallment).where(CardInstallment.purchase_id == purchase_id)
        )
        return list(result.scalars().all())

    async def list_for_invoice(self, invoice_id: uuid.UUID) -> list[CardInstallment]:
        result = await self._session.execute(
            select(CardInstallment).where(CardInstallment.invoice_id == invoice_id)
        )
        return list(result.scalars().all())

    async def sum_pending_amount_for_card(self, card_id: uuid.UUID) -> Decimal:
        result = await self._session.execute(
            select(func.coalesce(func.sum(CardInstallment.amount), 0))
            .join(Invoice, CardInstallment.invoice_id == Invoice.id)
            .where(Invoice.card_id == card_id, CardInstallment.status == CardInstallmentStatus.PENDING)
        )
        return Decimal(result.scalar_one())

    async def list_pending_invoices_for_user(
        self, user_id: uuid.UUID, horizon: date
    ) -> list[tuple[Invoice, str, Decimal]]:
        """Faturas em aberto com vencimento até `horizon`, de todos os
        cartões do usuário, com o valor em aberto já agregado — uma única
        query em vez de uma por cartão + uma por fatura (ver
        DashboardService._upcoming_invoices / NotificationService._due_items)."""
        outstanding = (
            select(
                CardInstallment.invoice_id.label("invoice_id"),
                func.coalesce(func.sum(CardInstallment.amount), 0).label("outstanding"),
            )
            .where(CardInstallment.status == CardInstallmentStatus.PENDING)
            .group_by(CardInstallment.invoice_id)
            .subquery()
        )
        result = await self._session.execute(
            select(Invoice, CreditCard.name, outstanding.c.outstanding)
            .join(CreditCard, Invoice.card_id == CreditCard.id)
            .join(outstanding, outstanding.c.invoice_id == Invoice.id)
            .where(
                CreditCard.user_id == user_id,
                Invoice.status != InvoiceStatus.PAID,
                Invoice.due_date <= horizon,
            )
        )
        return [(invoice, name, Decimal(amount)) for invoice, name, amount in result.all()]
