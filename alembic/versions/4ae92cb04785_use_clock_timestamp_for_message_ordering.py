"""
use clock_timestamp for message ordering
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4ae92cb04785'
down_revision: Union[str, Sequence[str], None] = '0ef36d2eebf4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.alter_column(
        'messages', 'created_at',
        server_default=sa.text('clock_timestamp()'),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.alter_column(
        'messages', 'created_at',
        server_default=sa.text('now()'),
    )