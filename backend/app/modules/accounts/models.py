import uuid
from datetime import date as date_
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    Enum as SAEnum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.modules.accounts.domain import AccountType


class Account(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "accounts"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    type: Mapped[AccountType] = mapped_column(SAEnum(AccountType, name="account_type"), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="BRL")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    lines: Mapped[list["JournalLine"]] = relationship(back_populates="account")


class JournalEntry(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "journal_entries"
    # A19: índice único PARCIAL (só considera linhas com reverses_entry_id
    # preenchido) — garante no banco, não só na aplicação, que o MESMO
    # lançamento original nunca é apontado por dois estornos diferentes.
    # Rede de segurança contra uma corrida que o `has_been_reversed` (ver
    # LedgerService.reverse_entry_for_module) checado em Python sozinho não
    # cobriria: duas transações concorrentes podem ler "ainda não
    # estornado" as duas antes de qualquer uma confirmar.
    __table_args__ = (
        Index(
            "uq_journal_entries_reverses_entry_id",
            "reverses_entry_id",
            unique=True,
            postgresql_where=text("reverses_entry_id IS NOT NULL"),
        ),
        # D2: toda consulta de relatório/previsão filtra por usuário E por
        # período (`occurred_on`) nesta tabela — a maior do sistema. Só o
        # índice de `user_id` sozinho (abaixo) não ajuda o filtro de data a
        # não varrer todas as linhas do usuário a cada consulta.
        Index("ix_journal_entries_user_id_occurred_on", "user_id", "occurred_on"),
        # D3: lado referenciado da FK composta de JournalLine — Postgres
        # exige uma constraint UNIQUE exatamente nas colunas referenciadas
        # (id sozinho já é único pela PK, mas (id, user_id) é uma coluna a
        # mais).
        UniqueConstraint("id", "user_id", name="uq_journal_entries_id_user_id"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    occurred_on: Mapped[date_] = mapped_column(Date, nullable=False)
    reverses_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("journal_entries.id"), nullable=True
    )
    # BL-06: categoria do lançamento — fonte única para "gasto por
    # categoria" (orçamento, hábitos, relatórios). Antes, só
    # `transactions.category_id` existia, e compra de cartão, obrigação e
    # regra recorrente nunca criam uma `Transaction` — o gasto real
    # existia no razão, mas era invisível para qualquer agregação "por
    # categoria", que lia só a tabela `transactions`. Nulo pra sempre em
    # transferências e em lançamentos sem categoria (usuário não quis
    # categorizar) — ver TransactionRepository/CategorySpend "Sem
    # categoria".
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("categories.id"), nullable=True, index=True
    )

    lines: Mapped[list["JournalLine"]] = relationship(
        back_populates="entry", cascade="all, delete-orphan"
    )


class JournalLine(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "journal_lines"
    __table_args__ = (
        # D3: FK composta, não uma simples journal_entry_id -> id — o banco
        # GARANTE que user_id nunca diverge do lançamento dono, em vez de
        # depender só da disciplina da aplicação (sempre passar o user_id
        # certo ao criar a linha), o que uma política de RLS direta exige
        # para não um dia mostrar/esconder a linha errada. Única FK em
        # journal_entry_id (não há outra simples para journal_entries.id
        # de propósito): duas FKs cobrindo a mesma coluna deixariam
        # `JournalEntry.lines`/`JournalLine.entry` ambíguos sobre qual
        # usar como condição de JOIN.
        ForeignKeyConstraint(
            ["journal_entry_id", "user_id"],
            ["journal_entries.id", "journal_entries.user_id"],
            name="fk_journal_lines_entry_user",
        ),
    )

    journal_entry_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"), nullable=False, index=True)
    # D3: copiado do lançamento dono (JournalEntry.user_id) na criação —
    # ver LedgerService.post_entry/reverse_entry_for_module — para a
    # política de RLS comparar direto, sem EXISTS/junção (journal_lines é
    # a maior tabela do sistema).
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)

    entry: Mapped["JournalEntry"] = relationship(back_populates="lines")
    account: Mapped["Account"] = relationship(back_populates="lines")
