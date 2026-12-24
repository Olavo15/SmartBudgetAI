import uuid
from datetime import datetime

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity.models import (
    MfaChallenge,
    MfaRecoveryCode,
    MfaUsedCode,
    PasswordResetToken,
    User,
    UserSession,
)


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_email(self, email: str) -> User | None:
        # A19: comparação por `lower(email)`, não pelo valor cru — sem
        # isso, "C@exemplo.com" e "c@exemplo.com" eram aceitos como duas
        # contas distintas no cadastro (nenhuma constraint impedia), e o
        # login passava a depender de digitar o e-mail com a MESMA
        # capitalização usada no cadastro — na prática, "falha conforme o
        # teclado do celular" (autocapitalização da primeira letra, etc).
        # Case-insensitive aqui cobre tanto linhas antigas (gravadas antes
        # desta correção, em qualquer capitalização) quanto as novas (já
        # normalizadas para minúsculas em IdentityService.register).
        result = await self._session.execute(select(User).where(func.lower(User.email) == email.lower()))
        return result.scalar_one_or_none()

    async def get_by_id(self, user_id: uuid.UUID) -> User | None:
        result = await self._session.execute(select(User).where(User.id == user_id))
        return result.scalar_one_or_none()

    async def list_active_ids(self) -> list[uuid.UUID]:
        result = await self._session.execute(select(User.id).where(User.is_active.is_(True)))
        return list(result.scalars().all())

    def add(self, user: User) -> None:
        self._session.add(user)


class SessionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_token_hash(self, token_hash: str) -> UserSession | None:
        result = await self._session.execute(
            select(UserSession).where(UserSession.token_hash == token_hash)
        )
        return result.scalar_one_or_none()

    def add(self, user_session: UserSession) -> None:
        self._session.add(user_session)

    async def revoke(self, user_session: UserSession, revoked_at: datetime) -> None:
        user_session.revoked_at = revoked_at

    async def revoke_all_for_user(self, user_id: uuid.UUID, revoked_at: datetime) -> None:
        """Usado ao trocar a senha (reset) — invalida todas as sessões ativas
        do usuário, já que quem trocou a senha pode não ser mais quem estava
        logado nelas."""
        result = await self._session.execute(
            select(UserSession).where(
                UserSession.user_id == user_id, UserSession.revoked_at.is_(None)
            )
        )
        for user_session in result.scalars().all():
            user_session.revoked_at = revoked_at

    async def delete_expired(self, before: datetime) -> int:
        """D10: sessões vencidas (ou revogadas há tempo) só deixavam de ser
        ACEITAS — nunca eram removidas do banco, crescendo para sempre. Usa
        `before` (não `now()`) tanto para o prazo natural de expiração
        quanto para a revogação, com a mesma margem de retenção, para não
        apagar uma sessão revogada agora mesmo (ex.: por `/auth/logout`)
        antes de qualquer janela de auditoria curta ter passado."""
        result = await self._session.execute(
            delete(UserSession).where(
                or_(UserSession.expires_at < before, UserSession.revoked_at < before)
            )
        )
        return result.rowcount or 0


class MfaUsedCodeRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def try_mark_used(self, user_id: uuid.UUID, time_step: int) -> bool:
        """Marca o time-step como consumido de forma atômica (INSERT ...
        ON CONFLICT DO NOTHING) e devolve True só se esta chamada venceu a
        corrida. Evita o check-then-act (is_used + add) que, sob duas
        requisições concorrentes com o mesmo código (ex.: duplo clique),
        deixava a segunda estourar IntegrityError no flush em vez de
        simplesmente perder a corrida — mesma técnica já usada em
        knowledge/repository.py (EconomicIndicatorRepository.upsert)."""
        stmt = (
            pg_insert(MfaUsedCode)
            .values(user_id=user_id, time_step=time_step)
            .on_conflict_do_nothing(index_elements=["user_id", "time_step"])
            .returning(MfaUsedCode.id)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None


class MfaRecoveryCodeRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add_many(self, codes: list[MfaRecoveryCode]) -> None:
        for code in codes:
            self._session.add(code)

    async def delete_all_for_user(self, user_id: uuid.UUID) -> None:
        """Usado ao reativar o MFA (novo cadastro) ou ao desativar — códigos
        antigos não podem continuar valendo para um secret que já foi
        trocado/removido."""
        result = await self._session.execute(
            select(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user_id)
        )
        for code in result.scalars().all():
            await self._session.delete(code)

    async def try_consume(self, user_id: uuid.UUID, code_hash: str, now: datetime) -> bool:
        """Marca o código como usado de forma atômica (UPDATE ... WHERE
        used_at IS NULL) e devolve True só se esta chamada venceu a corrida
        — mesmo raciocínio de MfaUsedCodeRepository.try_mark_used, para duas
        tentativas concorrentes com o mesmo código de recuperação não
        poderem logar as duas."""
        stmt = (
            update(MfaRecoveryCode)
            .where(
                MfaRecoveryCode.user_id == user_id,
                MfaRecoveryCode.code_hash == code_hash,
                MfaRecoveryCode.used_at.is_(None),
            )
            .values(used_at=now)
        )
        result = await self._session.execute(stmt)
        return result.rowcount > 0

    async def count_remaining(self, user_id: uuid.UUID) -> int:
        result = await self._session.execute(
            select(MfaRecoveryCode).where(
                MfaRecoveryCode.user_id == user_id, MfaRecoveryCode.used_at.is_(None)
            )
        )
        return len(result.scalars().all())


class PasswordResetRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, token: PasswordResetToken) -> None:
        self._session.add(token)

    async def try_consume(self, token_hash: str, now: datetime) -> uuid.UUID | None:
        """A19: marca como usado de forma ATÔMICA (`UPDATE ... WHERE
        consumed_at IS NULL ... RETURNING`) — a versão antiga lia o token
        (`get_by_token_hash`), conferia `consumed_at is None` em Python, e só
        DEPOIS escrevia `consumed_at` numa chamada separada
        (`IdentityService.confirm_password_reset`). Duas requisições
        concorrentes com o MESMO token (ex.: o usuário clicou duas vezes, ou
        o link vazou) liam `consumed_at is None` as duas antes de qualquer
        uma escrever, e as duas trocavam a senha. A checagem de validade
        (`expires_at >= now`) entra na MESMA cláusula WHERE: um token
        expirado não pode ser "consumido com sucesso" (o que devolveria o
        `user_id` e deixaria o chamador prosseguir com a troca de senha)."""
        stmt = (
            update(PasswordResetToken)
            .where(
                PasswordResetToken.token_hash == token_hash,
                PasswordResetToken.consumed_at.is_(None),
                PasswordResetToken.expires_at >= now,
            )
            .values(consumed_at=now)
            .returning(PasswordResetToken.user_id)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def invalidate_all_other_tokens_for_user(
        self, user_id: uuid.UUID, except_token_hash: str, now: datetime
    ) -> None:
        """A19: pedir reset de senha mais de uma vez gera um token novo a
        cada vez, mas nunca invalidava os anteriores — qualquer link de
        reset antigo ainda não expirado (ex.: um e-mail velho reencontrado,
        ou um dos vários pedidos enviados) continuava podendo trocar a
        senha, mesmo depois de UM deles já ter sido usado com sucesso."""
        await self._session.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.user_id == user_id,
                PasswordResetToken.token_hash != except_token_hash,
                PasswordResetToken.consumed_at.is_(None),
            )
            .values(consumed_at=now)
        )

    async def delete_expired(self, before: datetime) -> int:
        """D10: mesma razão de `SessionRepository.delete_expired` — tokens de
        reset vencidos (ou já consumidos) nunca eram removidos do banco."""
        result = await self._session.execute(
            delete(PasswordResetToken).where(
                or_(PasswordResetToken.expires_at < before, PasswordResetToken.consumed_at < before)
            )
        )
        return result.rowcount or 0


class MfaChallengeRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_token_hash(self, token_hash: str) -> MfaChallenge | None:
        result = await self._session.execute(
            select(MfaChallenge).where(MfaChallenge.challenge_token_hash == token_hash)
        )
        return result.scalar_one_or_none()

    def add(self, challenge: MfaChallenge) -> None:
        self._session.add(challenge)

    async def consume(self, challenge: MfaChallenge, consumed_at: datetime) -> None:
        challenge.consumed_at = consumed_at

    async def register_failed_attempt(self, challenge: MfaChallenge, now: datetime, max_attempts: int) -> None:
        """Incrementa `attempts` e invalida o desafio (`consumed_at`) ao
        chegar no limite — numa transação própria (commit imediato), já que
        o chamador vai levantar uma exceção logo em seguida e a sessão da
        request nunca chega a dar `db.commit()` (ver IdentityService.
        verify_mfa_challenge); sem isso o contador seria sempre desfeito e
        o mesmo desafio aceitaria tentativas infinitas até expirar sozinho."""
        challenge.attempts += 1
        if challenge.attempts >= max_attempts:
            challenge.consumed_at = now
        await self._session.commit()

    async def delete_expired(self, before: datetime) -> int:
        """D10: mesma razão de `SessionRepository.delete_expired` — desafios
        de MFA vencidos (ou já consumidos) nunca eram removidos do banco."""
        result = await self._session.execute(
            delete(MfaChallenge).where(
                or_(MfaChallenge.expires_at < before, MfaChallenge.consumed_at < before)
            )
        )
        return result.rowcount or 0
