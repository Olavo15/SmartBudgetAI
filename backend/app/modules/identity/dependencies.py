from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import ForbiddenError
from app.core.rls_context import set_rls_user
from app.database.session import get_db_session
from app.modules.identity.models import User
from app.modules.identity.service import IdentityService

_bearer_scheme = HTTPBearer()


def get_identity_service(session: AsyncSession = Depends(get_db_session)) -> IdentityService:
    settings = get_settings()
    return IdentityService(session, session_expire_days=settings.session_expire_days)


async def get_current_user(
    db: AsyncSession = Depends(get_db_session),
    credentials: HTTPAuthorizationCredentials = Depends(_bearer_scheme),
    identity_service: IdentityService = Depends(get_identity_service),
) -> User:
    user = await identity_service.get_current_user(credentials.credentials)
    # A partir daqui, qualquer consulta nesta mesma transação só enxerga
    # linhas deste usuário (Row-Level Security) — ver app/core/rls.py.
    await set_rls_user(db, user.id)
    return user


async def require_admin(current_user: User = Depends(get_current_user)) -> User:
    """Dependency para operações administrativas/de manutenção (ex.: refresh
    manual de indicadores econômicos compartilhados) que não devem ficar
    abertas a qualquer usuário autenticado."""
    if not current_user.is_admin:
        raise ForbiddenError("Esta operação é restrita a administradores.")
    return current_user
