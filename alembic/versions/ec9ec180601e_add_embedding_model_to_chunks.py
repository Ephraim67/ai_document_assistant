"""add embedding_model to chunks

Revision ID: ec9ec180601e
Revises: e3095b285f38
Create Date: 2026-07-24 14:35:52.617052

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'ec9ec180601e'
down_revision: Union[str, Sequence[str], None] = 'e3095b285f38'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # NOTE: autogenerate also proposed dropping and recreating
    # 'chunks_embedding_hnsw' here. That index is created by
    # ensure_indexes() in app/db.py, not expressed in the SQLAlchemy
    # model, so autogenerate always sees it as "not in metadata" and
    # wants to remove it -- a false positive, removed by hand. NEVER
    # apply that drop_index/create_index pair; it would silently
    # regress /ask from an HNSW-accelerated search to a full
    # sequential scan over every chunk. Every future migration that
    # touches the chunks table should be re-checked for this same
    # false positive before running upgrade.
    op.add_column('chunks', sa.Column('embedding_model', sa.String(length=100), nullable=True))
    op.create_index(op.f('ix_chunks_embedding_model'), 'chunks', ['embedding_model'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_chunks_embedding_model'), table_name='chunks')
    op.drop_column('chunks', 'embedding_model')
