import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(255), index=True, nullable=False)

    # A19: único por `lower(email)`, não pelo valor cru — uma constraint
    # única comum (`unique=True`) em `email` não impedia "C@exemplo.com" e
    # "c@exemplo.com" de virarem duas linhas distintas; a comparação
    # case-insensitive em UserRepository.get_by_email só funciona de
    # verdade combinada com esta garantia no nível do banco.
    __table_args__ = (Index("ix_users_email_lower", func.lower(email), unique=True),)
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # `mfa_secret_encrypted` é escrito já na etapa de enroll (antes da
    # confirmação) para o QR code poder ser gerado de novo se o usuário
    # recarregar a tela — só passa a exigir segundo fator no login quando
    # `mfa_enabled` vira True (ver IdentityService.confirm_mfa_enrollment).
    mfa_secret_encrypted: Mapped[str | None] = mapped_column(String(255), nullable=True)
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Prazo e sessão do secret PENDENTE (ainda não confirmado): sem isso, o
    # secret pendente era reaproveitado indefinidamente e para qualquer
    # sessão — uma sessão roubada por poucos minutos conseguia "plantar" um
    # secret que a vítima, ao confirmar o MFA depois, acabava ativando sem
    # saber que o invasor também o conhecia (ver
    # IdentityService.start_mfa_enrollment).
    mfa_secret_pending_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    mfa_secret_pending_session_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)

    has_seen_tutorial: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # B13: prova de consentimento aos Termos de Uso/Política de Privacidade
    # (ver packages/app-ui/src/pages/legal.rs) — qual versão e quando, para
    # existir um registro de auditoria do aceite (antes, o checkbox de
    # aceite no cadastro era só uma trava de UI, nunca chegava ao backend).
    terms_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    terms_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # A17: horário silencioso de notificações ("22h às 7h") era comparado
    # contra a hora em UTC — virava "19h às 4h" de verdade em Brasília. Um
    # nome de fuso IANA (não um offset fixo) respeita horário de verão onde
    # existir e nunca fica desatualizado por si só.
    timezone: Mapped[str] = mapped_column(String(64), default="America/Sao_Paulo", nullable=False)

    sessions: Mapped[list["UserSession"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class UserSession(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "user_sessions"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped["User"] = relationship(back_populates="sessions")


class MfaChallenge(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Ticket de curta duração emitido após senha correta quando o usuário
    tem MFA ativado — só vira uma sessão de verdade se o código TOTP certo
    for apresentado a tempo (ver IdentityService.verify_mfa_challenge).

    Sem RLS de propósito, mesma razão de `user_sessions`: é consultado pelo
    hash do token antes de sabermos quem é o usuário atual."""

    __tablename__ = "mfa_challenges"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    challenge_token_hash: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Conta códigos errados contra ESTE desafio (ver
    # IdentityService._register_failed_mfa_attempt); ao chegar a 5, o
    # desafio é invalidado (consumed_at) mesmo sem nunca ter tido um código
    # certo — sem isso, um mesmo challenge_token aceitava tentativas TOTP
    # ilimitadas até expirar sozinho em 5 minutos.
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")


class MfaUsedCode(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Registra o time-step TOTP já consumido por usuário, para impedir
    reuso do mesmo código dentro da janela de validade (`valid_window=1` em
    `app/modules/identity/totp.py` aceita o step atual e os vizinhos)."""

    __tablename__ = "mfa_used_codes"
    __table_args__ = (UniqueConstraint("user_id", "time_step", name="uq_mfa_used_codes_user_time_step"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    time_step: Mapped[int] = mapped_column(BigInteger, nullable=False)


class MfaRecoveryCode(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A9: 10 códigos de uso único gerados ao confirmar o cadastro de MFA
    (ver IdentityService.confirm_mfa_enrollment), mostrados UMA vez ao
    usuário — sem isso, perder o celular com o autenticador (sem nenhum
    código de recuperação) significava perder o acesso à conta para
    sempre, já que redefinir a senha (de propósito) não desativa o MFA."""

    __tablename__ = "mfa_recovery_codes"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    code_hash: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PasswordResetToken(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Sem RLS de propósito, mesma razão de `user_sessions`/`mfa_challenges`:
    é consultado pelo hash do token antes de sabermos quem é o usuário atual."""

    __tablename__ = "password_reset_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
