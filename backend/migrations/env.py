from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.core.config import get_settings
from app.database.base import Base
from app.modules.accounts import models as accounts_models  # noqa: F401
from app.modules.cards import models as cards_models  # noqa: F401
from app.modules.categorization import models as categorization_models  # noqa: F401
from app.modules.debts import models as debts_models  # noqa: F401
from app.modules.evaluation import models as evaluation_models  # noqa: F401
from app.modules.feedback import models as feedback_models  # noqa: F401
from app.modules.identity import models as identity_models  # noqa: F401
from app.modules.knowledge import models as knowledge_models  # noqa: F401
from app.modules.memory import models as memory_models  # noqa: F401
from app.modules.notifications import models as notifications_models  # noqa: F401
from app.modules.obligations import models as obligations_models  # noqa: F401
from app.modules.ops import models as ops_models  # noqa: F401
from app.modules.payments import models as payments_models  # noqa: F401
from app.modules.planning import models as planning_models  # noqa: F401
from app.modules.smartai import models as smartai_models  # noqa: F401
from app.modules.transactions import models as transactions_models  # noqa: F401

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _sync_database_url() -> str:
    settings = get_settings()
    return settings.database_url.replace("postgresql+asyncpg", "postgresql+psycopg")


def run_migrations_offline() -> None:
    context.configure(
        url=_sync_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = _sync_database_url()
    connectable = engine_from_config(configuration, prefix="sqlalchemy.", poolclass=pool.NullPool)

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
