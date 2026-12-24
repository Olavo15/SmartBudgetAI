"""categorization state json not pickle

Revision ID: 1bcc6599d534
Revises: 41ff661db74a
Create Date: 2026-12-23 16:31:14.545052

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '1bcc6599d534'
down_revision: str | None = '41ff661db74a'
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    # A19: o estado antigo era `pickle.dumps(...)` — não dá pra converter
    # esses bytes pra JSON em SQL, e o próprio ponto desta migração é parar
    # de confiar neles (desserializar pickle vindo do banco executa
    # qualquer código embutido nesses bytes). Como esta tabela é só um
    # cache de aprendizado incremental que se repopula sozinho com o uso,
    # apagar as linhas existentes é seguro: o pior caso é a sugestão
    # automática voltar a exigir MIN_SAMPLES_FOR_SUGGESTION amostras novas
    # antes de sugerir de novo, por usuário.
    op.execute("DELETE FROM categorization_models")
    op.alter_column(
        "categorization_models",
        "state",
        existing_type=sa.LargeBinary(),
        type_=sa.JSON(),
        postgresql_using="'{}'::json",
        nullable=False,
    )


def downgrade() -> None:
    op.execute("DELETE FROM categorization_models")
    op.alter_column(
        "categorization_models",
        "state",
        existing_type=sa.JSON(),
        type_=sa.LargeBinary(),
        postgresql_using="''::bytea",
        nullable=False,
    )
