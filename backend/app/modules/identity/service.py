import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import decrypt_secret, encrypt_secret
from app.core.errors import (
    ConflictError,
    InvalidCredentialError,
    InvalidMfaCodeError,
    SessionExpiredError,
    UnauthorizedError,
    ValidationAppError,
)
from app.core.rate_limit import enforce_rate_limit
from app.core.rls_context import set_rls_user
from app.database.base import utcnow
from app.modules.accounts.domain import AccountType
from app.modules.accounts.service import LedgerService
from app.modules.identity.models import MfaChallenge, MfaRecoveryCode, PasswordResetToken, User, UserSession
from app.modules.transactions.domain import CategoryKind
from app.modules.transactions.service import TransactionService
from app.modules.identity.repository import (
    MfaChallengeRepository,
    MfaRecoveryCodeRepository,
    MfaUsedCodeRepository,
    PasswordResetRepository,
    SessionRepository,
    UserRepository,
)
from app.modules.identity.security import (
    _DUMMY_PASSWORD_HASH,
    generate_challenge_token,
    generate_recovery_codes,
    generate_session_token,
    hash_password_async,
    hash_token,
    verify_password_async,
)
from app.modules.identity.totp import (
    build_provisioning_uri,
    build_qr_code_data_uri,
    generate_totp_secret,
    matching_time_step,
)

_MFA_CHALLENGE_TTL_MINUTES = 5
_PASSWORD_RESET_TTL_MINUTES = 30
_MFA_PENDING_SECRET_TTL_MINUTES = 10
_MFA_CHALLENGE_MAX_ATTEMPTS = 5
_MFA_RATE_LIMIT_MAX_ATTEMPTS = 10
_MFA_RATE_LIMIT_WINDOW_SECONDS = 900

# B10: sem isso, uma conta recém-criada não tinha NENHUMA conta cadastrada —
# o primeiro gasto exigia que o usuário já soubesse que precisava criar uma
# conta "Ativo" (de onde sai o dinheiro) e outra "Despesa" (contrapartida
# contábil do lançamento) antes de conseguir registrar qualquer coisa.
_DEFAULT_WALLET_ACCOUNT_NAME = "Carteira"
_DEFAULT_EXPENSE_ACCOUNT_NAME = "Despesas"
_DEFAULT_INCOME_ACCOUNT_NAME = "Receitas"
# Mesmo raciocínio de B10, mas para Vencimentos/Dívidas: registrar uma
# obrigação ou uma dívida exige uma conta de PASSIVO (o que se deve), além
# da conta de despesa — sem uma conta de passivo padrão, o formulário
# aparecia vazio e o usuário ficava bloqueado até criar uma na mão, sem
# saber que precisava fazer isso nem o que "conta de passivo" significa.
_DEFAULT_LIABILITY_ACCOUNT_NAME = "Contas a pagar"
_DEFAULT_CATEGORIES: tuple[tuple[str, CategoryKind], ...] = (
    ("Alimentação", CategoryKind.EXPENSE),
    ("Transporte", CategoryKind.EXPENSE),
    ("Moradia", CategoryKind.EXPENSE),
    ("Mercado", CategoryKind.EXPENSE),
    ("Saúde", CategoryKind.EXPENSE),
    ("Educação", CategoryKind.EXPENSE),
    ("Lazer", CategoryKind.EXPENSE),
    ("Contas e assinaturas", CategoryKind.EXPENSE),
    ("Outros", CategoryKind.EXPENSE),
    ("Salário", CategoryKind.INCOME),
)

# B13 (direito de eliminação da LGPD — ver docs/LGPD.md seção 4): ordem de
# exclusão ao apagar uma conta, tabelas-filhas antes das tabelas-pai, para
# nunca violar uma FK. Cobre toda tabela com dado pessoal do usuário no
# sistema — a mesma lista que define RLS (app.core.rls.DIRECT_USER_TABLES e
# INDIRECT_POLICIES), mais as 5 tabelas deliberadamente sem RLS que ainda
# têm `user_id` direto (sessions e os tickets de MFA/reset de senha,
# buscados por hash/user_id antes de haver uma sessão — ver app/core/rls.py).
_ACCOUNT_DELETION_ORDER: tuple[str, ...] = (
    "journal_lines",
    "card_installments",
    "payment_allocations",
    "goal_contributions",
    "messages",
    "debt_installments",
    "mfa_used_codes",
    "mfa_challenges",
    "mfa_recovery_codes",
    "password_reset_tokens",
    "user_sessions",
    "categorization_feedback",
    "categorization_models",
    "forecast_snapshots",
    "feedback_entries",
    "notifications",
    "notification_preferences",
    "memory_facts",
    "budgets",
    "card_purchases",
    "invoices",
    "payments",
    "goals",
    "conversations",
    "debts",
    "obligations",
    "credit_cards",
    "recurring_rules",
    "transactions",
    # BL-06: journal_entries.category_id (e card_purchases/obligations/
    # recurring_rules.category_id, todos já apagados acima) referenciam
    # categories — precisa sair ANTES de categories, não depois.
    "journal_entries",
    "categories",
    "accounts",
)

# B13: fora do export (ver export_account_data) — só guardam hashes de
# segredos de autenticação (nunca o segredo em si), sem valor de
# portabilidade para o usuário. Ainda assim precisam ser apagadas em
# delete_account, por isso continuam em _ACCOUNT_DELETION_ORDER.
_TABLES_EXCLUDED_FROM_EXPORT = frozenset(
    {"mfa_used_codes", "mfa_challenges", "mfa_recovery_codes", "password_reset_tokens", "user_sessions"}
)

# B13: tabelas sem `user_id` direto — mesma posse verificada por
# app.core.rls.INDIRECT_POLICIES, mas reescrita com `:user_id` como bind
# param em vez de `current_setting('app.current_user_id', ...)`: a política
# de RLS só é avaliada quando o contexto de RLS da requisição já está
# definido (ver set_rls_user em identity/dependencies.py), o que NUNCA é
# verdade nos testes de serviço diretos (usam a role dona, sem RLS) — usar a
# mesma expressão ali faria delete_account/export_account_data "funcionar"
# silenciosamente incompleto (zero linhas) sempre que chamado fora de uma
# requisição HTTP de verdade.
_INDIRECT_TABLE_OWNERSHIP: dict[str, str] = {
    # D3: journal_lines tem user_id direto agora (ver app/core/rls.py) —
    # cai no ramo `else` de delete_account/export_account_data abaixo,
    # igual a qualquer outra tabela de DIRECT_USER_TABLES.
    "invoices": "card_id IN (SELECT id FROM credit_cards WHERE user_id = :user_id)",
    "card_purchases": "card_id IN (SELECT id FROM credit_cards WHERE user_id = :user_id)",
    "card_installments": "purchase_id IN (SELECT id FROM card_purchases WHERE card_id IN (SELECT id FROM credit_cards WHERE user_id = :user_id))",
    "debt_installments": "debt_id IN (SELECT id FROM debts WHERE user_id = :user_id)",
    "payment_allocations": "payment_id IN (SELECT id FROM payments WHERE user_id = :user_id)",
    "goal_contributions": "goal_id IN (SELECT id FROM goals WHERE user_id = :user_id)",
    "messages": "conversation_id IN (SELECT id FROM conversations WHERE user_id = :user_id)",
}


@dataclass(frozen=True)
class LoginResult:
    """Resultado da etapa 1 do login (e-mail + senha).

    Se `mfa_required` for True, `access_token` vem vazio e o chamador deve
    usar `challenge_token` em `verify_mfa_challenge` junto com o código TOTP
    para só então receber uma sessão de verdade."""

    user: User
    mfa_required: bool
    access_token: str | None = None
    challenge_token: str | None = None


@dataclass(frozen=True)
class MfaEnrollment:
    secret: str
    provisioning_uri: str
    qr_code_data_uri: str


class IdentityService:
    def __init__(self, session: AsyncSession, session_expire_days: int = 30) -> None:
        self._db = session
        self._users = UserRepository(session)
        self._sessions = SessionRepository(session)
        self._mfa_challenges = MfaChallengeRepository(session)
        self._mfa_used_codes = MfaUsedCodeRepository(session)
        self._mfa_recovery_codes = MfaRecoveryCodeRepository(session)
        self._password_resets = PasswordResetRepository(session)
        self._session_expire_days = session_expire_days
        self._ledger = LedgerService(session)
        self._transactions = TransactionService(session)

    async def _consume_totp_code(self, user_id: uuid.UUID, secret: str, code: str) -> bool:
        """Valida `code` e, se válido, registra o time-step como consumido —
        um código TOTP já aceito não pode ser reaproveitado dentro da mesma
        janela de validade (replay de login, de enroll/confirm ou de disable)."""
        step = matching_time_step(secret, code)
        if step is None:
            return False
        return await self._mfa_used_codes.try_mark_used(user_id, step)

    async def register(
        self, email: str, password: str, name: str, terms_version: str | None = None
    ) -> User:
        """`terms_version` é opcional só para não quebrar os muitos testes
        que criam usuários sem passar por HTTP — a rota de registro de
        verdade (ver routes.py) sempre a envia, exigida pelo schema
        (RegisterRequest.terms_version)."""
        # A19: grava sempre em minúsculas — combinado com a comparação
        # case-insensitive de `get_by_email`, impede "C@exemplo.com" e
        # "c@exemplo.com" virarem duas contas distintas.
        email = email.strip().lower()
        existing = await self._users.get_by_email(email)
        if existing is not None:
            raise ConflictError("Email já cadastrado.")

        user = User(
            email=email,
            name=name,
            password_hash=await hash_password_async(password),
            terms_version=terms_version,
            terms_accepted_at=utcnow() if terms_version else None,
        )
        self._users.add(user)
        await self._db.flush()
        # Bug real encontrado rodando a aplicação de ponta a ponta (não pego
        # pela suíte de testes — ver D1 do relatório: `db_session` conecta
        # como DONA das tabelas, que ignora RLS por padrão; só a conexão de
        # runtime de verdade, pela role restrita `smartbudget_app`, aplica a
        # política). `/auth/register` não passa por `get_current_user` (o
        # usuário ainda não está autenticado), que é o ÚNICO lugar que
        # chamava `set_rls_user` — sem isso, `app.current_user_id` ficava
        # NULL durante toda a transação do cadastro, e a política de RLS de
        # `accounts` (nega por padrão sem esse valor) rejeitava a criação
        # das contas padrão do bootstrap com "new row violates row-level
        # security policy". Seguro chamar aqui: a partir deste ponto, cada
        # escrita desta transação já pertence ao usuário recém-criado.
        await set_rls_user(self._db, user.id)
        await self._bootstrap_default_ledger(user.id)
        return user

    async def _bootstrap_default_ledger(self, user_id: uuid.UUID) -> None:
        """Cria as contas e categorias padrão de uma conta nova (ver
        _DEFAULT_*): sem isso, a tela de "Nova transação" sempre mostrava
        "Selecione as contas." (nenhuma conta de ativo nem de despesa/receita
        cadastrada) até o usuário criar manualmente as contas contábeis que
        o lançamento em partidas dobradas exige — algo que ninguém sem
        formação em contabilidade saberia fazer sozinho. A conta de passivo
        padrão cobre o mesmo problema para Vencimentos/Dívidas, que exigem
        uma conta de passivo além da de despesa."""
        await self._ledger.create_account(user_id, _DEFAULT_WALLET_ACCOUNT_NAME, AccountType.ASSET)
        await self._ledger.create_account(user_id, _DEFAULT_EXPENSE_ACCOUNT_NAME, AccountType.EXPENSE)
        await self._ledger.create_account(user_id, _DEFAULT_INCOME_ACCOUNT_NAME, AccountType.INCOME)
        await self._ledger.create_account(user_id, _DEFAULT_LIABILITY_ACCOUNT_NAME, AccountType.LIABILITY)
        for name, kind in _DEFAULT_CATEGORIES:
            await self._transactions.create_category(user_id, name, kind)

    async def authenticate(self, email: str, password: str) -> User:
        user = await self._users.get_by_email(email)
        # D7: verifica SEMPRE, mesmo quando o usuário não existe — contra
        # um hash fictício nesse caso (ver _DUMMY_PASSWORD_HASH), para o
        # tempo de resposta não denunciar se o e-mail está cadastrado.
        password_hash = user.password_hash if user is not None else _DUMMY_PASSWORD_HASH
        password_valid = await verify_password_async(password, password_hash)
        if user is None or not user.is_active or not password_valid:
            raise UnauthorizedError("Credenciais inválidas.")
        return user

    async def login(self, email: str, password: str) -> LoginResult:
        """Etapa 1 do login. Se o usuário tem MFA ativado, não emite sessão
        ainda — devolve um ticket de curta duração que só vira sessão em
        `verify_mfa_challenge` com o código TOTP certo."""
        user = await self.authenticate(email, password)
        if not user.mfa_enabled:
            token = await self.issue_session(user)
            return LoginResult(user=user, mfa_required=False, access_token=token)

        challenge_token = generate_challenge_token()
        challenge = MfaChallenge(
            user_id=user.id,
            challenge_token_hash=hash_token(challenge_token),
            expires_at=utcnow() + timedelta(minutes=_MFA_CHALLENGE_TTL_MINUTES),
        )
        self._mfa_challenges.add(challenge)
        await self._db.flush()
        return LoginResult(user=user, mfa_required=True, challenge_token=challenge_token)

    async def verify_mfa_challenge(self, challenge_token: str, code: str) -> tuple[User, str]:
        """Etapa 2 do login: troca o ticket + código TOTP por uma sessão de verdade.

        Sem limite nenhum, um desafio válido por 5 minutos aceitava
        tentativas TOTP ilimitadas: com 3 códigos válidos por vez (janelas
        de tempo adjacentes), força bruta tinha ~50% de chance em ~231 mil
        tentativas — viável a 50 req/s. Agora cada código errado conta em
        `challenge.attempts` (invalida o desafio ao chegar em 5) e, por
        usuário, em um rate limit de 10 tentativas / 15 min."""
        challenge = await self._mfa_challenges.get_by_token_hash(hash_token(challenge_token))
        if challenge is None or challenge.consumed_at is not None or challenge.expires_at < utcnow():
            raise UnauthorizedError("Verificação de MFA inválida ou expirada.")

        user = await self._users.get_by_id(challenge.user_id)
        if user is None or not user.is_active or not user.mfa_enabled or user.mfa_secret_encrypted is None:
            raise UnauthorizedError("Verificação de MFA inválida ou expirada.")

        await enforce_rate_limit(f"mfa:{user.id}", _MFA_RATE_LIMIT_MAX_ATTEMPTS, _MFA_RATE_LIMIT_WINDOW_SECONDS)

        valid_totp = await self._consume_totp_code(user.id, decrypt_secret(user.mfa_secret_encrypted), code)
        # A9: se o código não bate como TOTP, tenta como código de
        # RECUPERAÇÃO (ver confirm_mfa_enrollment) — é assim que quem perdeu
        # o autenticador consegue entrar de novo sem precisar redefinir a
        # senha (que, de propósito, não desativa o MFA).
        valid_recovery_code = not valid_totp and await self._mfa_recovery_codes.try_consume(
            user.id, hash_token(code.strip().upper()), utcnow()
        )
        if not valid_totp and not valid_recovery_code:
            await self._mfa_challenges.register_failed_attempt(challenge, utcnow(), _MFA_CHALLENGE_MAX_ATTEMPTS)
            raise UnauthorizedError("Código de autenticação inválido.")

        await self._mfa_challenges.consume(challenge, utcnow())
        token = await self.issue_session(user)
        return user, token

    async def start_mfa_enrollment(self, user: User, password: str, session_token_hash: str) -> MfaEnrollment:
        """Gera um secret TOTP pendente de confirmação.

        Exige a senha atual: sem isso, qualquer sessão (ex.: um bearer
        token vazado por XSS, sem a senha) conseguia iniciar/reiniciar um
        enrollment de MFA.

        Reaproveita o secret pendente só dentro de 10 minutos e só para a
        MESMA sessão que o criou — sem isso, (1) qualquer sessão conseguia
        ver o secret pendente de outra sessão a qualquer momento (uma
        sessão roubada por alguns minutos "plantava" um secret que o dono,
        ao confirmar o MFA depois em outra sessão seguindo o fluxo normal,
        ativava sem saber que o invasor também o conhecia), e (2) reabrir a
        tela de Segurança antes de confirmar trocava o secret a cada
        chamada, invalidando o QR code já escaneado. Fora do prazo ou numa
        sessão diferente, gera um secret novo.

        Rejeita se o MFA já estiver ativo: sem este guard, chamar de novo
        com MFA já ligado gerava um secret NOVO e sobrescrevia o antigo —
        quem só tivesse o token de sessão (sem senha nem acesso ao
        autenticador da vítima) podia calcular um código a partir do secret
        novo e usá-lo em `disable_mfa` para desativar a proteção da conta.
        `mfa_enabled` só vira True em `confirm_mfa_enrollment`."""
        if not await verify_password_async(password, user.password_hash):
            raise InvalidCredentialError("Senha atual incorreta.")
        if user.mfa_enabled:
            raise ConflictError("MFA já está ativo. Desative antes de cadastrar outro dispositivo.")

        pending_still_valid = (
            user.mfa_secret_encrypted is not None
            and user.mfa_secret_pending_at is not None
            and user.mfa_secret_pending_at + timedelta(minutes=_MFA_PENDING_SECRET_TTL_MINUTES) > utcnow()
            and user.mfa_secret_pending_session_hash == session_token_hash
        )
        if pending_still_valid:
            secret = decrypt_secret(user.mfa_secret_encrypted)
        else:
            secret = generate_totp_secret()
            user.mfa_secret_encrypted = encrypt_secret(secret)
            user.mfa_secret_pending_at = utcnow()
            user.mfa_secret_pending_session_hash = session_token_hash
            await self._db.flush()

        provisioning_uri = build_provisioning_uri(secret, user.email)
        return MfaEnrollment(
            secret=secret,
            provisioning_uri=provisioning_uri,
            qr_code_data_uri=build_qr_code_data_uri(provisioning_uri),
        )

    def _clear_pending_mfa_secret(self, user: User) -> None:
        user.mfa_secret_encrypted = None
        user.mfa_secret_pending_at = None
        user.mfa_secret_pending_session_hash = None

    async def confirm_mfa_enrollment(self, user: User, code: str) -> list[str]:
        """Devolve os 10 códigos de recuperação em texto puro — a ÚNICA vez
        que eles existem fora do hash (ver MfaRecoveryCode) — para o
        chamador (ver routes.py) exibi-los ao usuário uma única vez (A9):
        sem eles, perder o autenticador (celular roubado/trocado/formatado)
        sem ter o secret TOTP anotado em outro lugar significava perder o
        acesso à conta para sempre, já que redefinir a senha não desativa o
        MFA de propósito (ver confirm_password_reset)."""
        if user.mfa_secret_encrypted is None:
            raise ValidationAppError("Nenhum cadastro de MFA pendente para este usuário.")
        await enforce_rate_limit(f"mfa:{user.id}", _MFA_RATE_LIMIT_MAX_ATTEMPTS, _MFA_RATE_LIMIT_WINDOW_SECONDS)
        if not await self._consume_totp_code(user.id, decrypt_secret(user.mfa_secret_encrypted), code):
            # A7: 422/invalid_mfa_code, não 401 — este endpoint já exige uma
            # sessão válida (bearer token); um código errado aqui é um erro
            # de ENTRADA, não de sessão. Usar 401 disparava o logout
            # automático do cliente (ver ApiClient::handle_unauthorized) só
            # por ter digitado o código errado, sem nenhuma mensagem — a
            # tela simplesmente voltava para o login.
            raise InvalidMfaCodeError("Código de autenticação inválido.")
        user.mfa_enabled = True
        user.mfa_secret_pending_at = None
        user.mfa_secret_pending_session_hash = None

        # Códigos antigos (de uma ativação anterior, se o usuário desativou
        # e reativou o MFA) não podem continuar valendo para o secret novo.
        await self._mfa_recovery_codes.delete_all_for_user(user.id)
        plaintext_codes = generate_recovery_codes()
        self._mfa_recovery_codes.add_many(
            [MfaRecoveryCode(user_id=user.id, code_hash=hash_token(code)) for code in plaintext_codes]
        )
        await self._db.flush()
        return plaintext_codes

    async def disable_mfa(self, user: User, code: str, password: str) -> None:
        # Exige a senha atual: sem isso, uma sessão roubada (sem a senha,
        # sem o autenticador original) que conseguisse calcular um código a
        # partir de um secret recém-plantado (ver start_mfa_enrollment)
        # podia desativar a proteção da conta.
        if not await verify_password_async(password, user.password_hash):
            raise InvalidCredentialError("Senha atual incorreta.")
        if not user.mfa_enabled or user.mfa_secret_encrypted is None:
            raise ValidationAppError("MFA não está ativado para este usuário.")
        await enforce_rate_limit(f"mfa:{user.id}", _MFA_RATE_LIMIT_MAX_ATTEMPTS, _MFA_RATE_LIMIT_WINDOW_SECONDS)
        if not await self._consume_totp_code(user.id, decrypt_secret(user.mfa_secret_encrypted), code):
            # A7: mesmo raciocínio de confirm_mfa_enrollment — inclusive
            # reaproveitar o código já usado na ativação (replay bloqueado
            # por _consume_totp_code) cai aqui, e também não é motivo para
            # derrubar a sessão.
            raise InvalidMfaCodeError("Código de autenticação inválido.")
        user.mfa_enabled = False
        self._clear_pending_mfa_secret(user)
        # A9: códigos de recuperação não têm mais nenhum propósito sem o
        # MFA ativo, e não podem sobreviver para uma reativação futura.
        await self._mfa_recovery_codes.delete_all_for_user(user.id)
        await self._db.flush()

    async def delete_account(self, user: User, password: str, mfa_code: str | None) -> None:
        """Exclusão definitiva da conta e de TODO dado pessoal do usuário
        (B13 — direito de eliminação da LGPD, ver docs/LGPD.md seção 4).
        Exige a senha (e o código MFA, se ativado) pelo mesmo motivo de
        disable_mfa: uma sessão roubada sozinha não pode apagar a conta da
        vítima — a ação é irreversível.

        Cada tabela é limpa pela MESMA condição de posse usada em
        `_INDIRECT_TABLE_OWNERSHIP`/`app.core.rls.INDIRECT_POLICIES`, para
        nunca divergir do que a RLS já define como "dado deste usuário"."""
        if not await verify_password_async(password, user.password_hash):
            raise InvalidCredentialError("Senha atual incorreta.")
        if user.mfa_enabled:
            if (
                mfa_code is None
                or user.mfa_secret_encrypted is None
                or not await self._consume_totp_code(user.id, decrypt_secret(user.mfa_secret_encrypted), mfa_code)
            ):
                # A7: mesmo raciocínio de disable_mfa/confirm_mfa_enrollment.
                raise InvalidMfaCodeError("Código de autenticação inválido.")

        user_id = str(user.id)
        for table in _ACCOUNT_DELETION_ORDER:
            if table in _INDIRECT_TABLE_OWNERSHIP:
                await self._db.execute(
                    text(f"DELETE FROM {table} WHERE {_INDIRECT_TABLE_OWNERSHIP[table]}"), {"user_id": user_id}
                )
            else:
                await self._db.execute(text(f"DELETE FROM {table} WHERE user_id = :user_id"), {"user_id": user_id})

        await self._db.delete(user)
        await self._db.flush()

    async def export_account_data(self, user: User) -> dict:
        """Portabilidade dos dados (B13 — direito de portabilidade da LGPD,
        ver docs/LGPD.md seção 4): um dump estruturado com todo dado pessoal
        do usuário, tabela por tabela, na mesma lista de tabelas usada por
        `delete_account` — assim nenhuma tabela pode ficar de fora de um dos
        dois sem ficar de fora do outro."""
        export: dict[str, object] = {
            "user": {
                "id": str(user.id),
                "email": user.email,
                "name": user.name,
                "created_at": user.created_at.isoformat() if user.created_at else None,
                "mfa_enabled": user.mfa_enabled,
                "terms_version": user.terms_version,
                "terms_accepted_at": user.terms_accepted_at.isoformat() if user.terms_accepted_at else None,
            }
        }
        user_id = str(user.id)
        for table in _ACCOUNT_DELETION_ORDER:
            if table in _TABLES_EXCLUDED_FROM_EXPORT:
                # Sessões/desafios de MFA/tokens de reset guardam só HASHES
                # (nunca o segredo em si — ver identity/models.py) e não têm
                # nenhum valor de portabilidade para o usuário; entram em
                # delete_account (precisam sumir), mas não aqui.
                continue
            if table in _INDIRECT_TABLE_OWNERSHIP:
                result = await self._db.execute(
                    text(f"SELECT * FROM {table} WHERE {_INDIRECT_TABLE_OWNERSHIP[table]}"), {"user_id": user_id}
                )
            else:
                result = await self._db.execute(
                    text(f"SELECT * FROM {table} WHERE user_id = :user_id"), {"user_id": user_id}
                )
            export[table] = [dict(row._mapping) for row in result.all()]
        return export

    async def update_profile(self, user: User, name: str) -> User:
        """U14: antes não havia nenhum jeito de trocar o nome estando
        logado — só no formulário de cadastro, uma única vez."""
        user.name = name
        await self._db.flush()
        return user

    async def accept_terms(self, user: User, terms_version: str) -> User:
        """BL-07: registra o aceite de uma versão NOVA dos Termos — chamado
        quando `user.terms_version` diverge de `CURRENT_TERMS_VERSION` (ver
        AcceptTermsRequest, que já recusa qualquer valor que não seja a
        versão vigente)."""
        user.terms_version = terms_version
        user.terms_accepted_at = utcnow()
        await self._db.flush()
        return user

    async def change_password(self, user: User, current_password: str, new_password: str) -> User:
        """U14: trocar a senha estando logado (antes só existia via "esqueci
        minha senha"). Exige a senha atual pelo mesmo motivo de disable_mfa/
        delete_account: uma sessão roubada sozinha não pode trocar a senha
        e travar o dono para fora."""
        if not await verify_password_async(current_password, user.password_hash):
            raise InvalidCredentialError("Senha atual incorreta.")
        user.password_hash = await hash_password_async(new_password)
        if not user.mfa_enabled:
            self._clear_pending_mfa_secret(user)
        # Mesmo raciocínio de confirm_password_reset: trocar a senha
        # invalida todas as sessões, inclusive esta — quem trocou precisa
        # entrar de novo com a senha nova, e qualquer outra sessão com a
        # senha antiga (ex.: vazada) perde o acesso imediatamente.
        await self._sessions.revoke_all_for_user(user.id, utcnow())
        await self._db.flush()
        return user

    async def mark_tutorial_seen(self, user: User) -> None:
        user.has_seen_tutorial = True
        await self._db.flush()

    async def issue_session(self, user: User) -> str:
        token = generate_session_token()
        user_session = UserSession(
            user_id=user.id,
            token_hash=hash_token(token),
            expires_at=utcnow() + timedelta(days=self._session_expire_days),
        )
        self._sessions.add(user_session)
        await self._db.flush()
        return token

    async def revoke_session(self, token: str) -> None:
        user_session = await self._sessions.get_by_token_hash(hash_token(token))
        if user_session is not None and user_session.revoked_at is None:
            await self._sessions.revoke(user_session, utcnow())

    async def revoke_all_sessions(self, user: User) -> None:
        """A8: "Sair de todos os dispositivos" — mesma operação já usada ao
        redefinir a senha, exposta aqui como ação explícita do usuário
        (ex.: suspeita de que o token vazou, já que ele fica em
        localStorage, legível por qualquer XSS)."""
        await self._sessions.revoke_all_for_user(user.id, utcnow())

    async def get_current_user(self, token: str) -> User:
        # A7: SessionExpiredError (code="session_expired"), não o
        # UnauthorizedError genérico — é o único caso em que o cliente
        # (packages/app-core/src/api.rs) deve derrubar a sessão local.
        user_session = await self._sessions.get_by_token_hash(hash_token(token))
        if (
            user_session is None
            or user_session.revoked_at is not None
            or user_session.expires_at < utcnow()
        ):
            raise SessionExpiredError("Sessão inválida ou expirada.")

        user = await self._users.get_by_id(user_session.user_id)
        if user is None or not user.is_active:
            raise SessionExpiredError("Sessão inválida ou expirada.")
        return user

    async def start_password_reset(self, email: str) -> str | None:
        """Sempre devolve sem erro, exista ou não o e-mail (não revela se a
        conta existe). Devolve o token em texto puro só para o chamador
        decidir se expõe em modo dev (ver app/core/email.py) ou agenda o
        envio de verdade em segundo plano (ver routes.py, BackgroundTasks) —
        em produção o token só chega ao usuário pelo e-mail enviado lá."""
        user = await self._users.get_by_email(email)
        if user is None:
            return None

        token = generate_session_token()
        reset_token = PasswordResetToken(
            user_id=user.id,
            token_hash=hash_token(token),
            expires_at=utcnow() + timedelta(minutes=_PASSWORD_RESET_TTL_MINUTES),
        )
        self._password_resets.add(reset_token)
        await self._db.flush()
        return token

    async def confirm_password_reset(self, token: str, new_password: str) -> User:
        token_hash = hash_token(token)
        now = utcnow()
        # A19: consumo atômico — ver PasswordResetRepository.try_consume.
        # Duas requisições concorrentes com o MESMO token (ou um token já
        # expirado) nunca mais conseguem as duas prosseguir: só uma vence a
        # corrida, a outra recebe `None` aqui e cai no mesmo erro genérico
        # de "inválido ou expirado".
        user_id = await self._password_resets.try_consume(token_hash, now)
        if user_id is None:
            raise UnauthorizedError("Link de redefinição inválido ou expirado.")

        user = await self._users.get_by_id(user_id)
        if user is None or not user.is_active:
            raise UnauthorizedError("Link de redefinição inválido ou expirado.")

        user.password_hash = await hash_password_async(new_password)
        if not user.mfa_enabled:
            # Limpa qualquer secret de MFA PENDENTE (ainda não confirmado):
            # se o motivo do reset foi suspeita de sessão comprometida, um
            # secret pendente plantado por essa sessão não pode sobreviver
            # à troca de senha. MFA já confirmado não é tocado aqui — reset
            # de senha nunca removeu o segundo fator de propósito.
            self._clear_pending_mfa_secret(user)
        # A19: qualquer OUTRO token de reset ainda não usado (de um pedido
        # anterior, ex.: o usuário clicou "esqueci a senha" mais de uma
        # vez) não pode continuar valendo depois que este já trocou a senha.
        await self._password_resets.invalidate_all_other_tokens_for_user(user.id, token_hash, now)
        # Trocar a senha invalida todas as sessões: quem tinha a sessão aberta
        # pode não ser mais quem controla a conta (ex.: a troca de senha foi
        # motivada por suspeita de acesso indevido).
        await self._sessions.revoke_all_for_user(user.id, now)
        await self._db.flush()
        return user
