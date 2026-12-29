"""add conversation pin and share fields

Revision ID: a7c2d9e4f1b3
Revises: f3a9c1b7e204
Create Date: 2026-12-29 12:00:00.000000

Additive migration only. Adds a non-null boolean pin flag with a false server
default, plus nullable share-token fields and a unique index for capability
links. No existing rows or tables are otherwise altered.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a7c2d9e4f1b3'
down_revision: Union[str, Sequence[str], None] = 'f3a9c1b7e204'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add pin and share columns to conversations."""
    op.add_column(
        'conversations',
        sa.Column(
            'pinned',
            sa.Boolean(),
            nullable=False,
            server_default=sa.false()
        )
    )
    op.add_column(
        'conversations',
        sa.Column('share_token', sa.String(length=64), nullable=True)
    )
    op.add_column(
        'conversations',
        sa.Column('shared_at', sa.DateTime(timezone=True), nullable=True)
    )
    op.create_index(
        op.f('ix_conversations_share_token'),
        'conversations',
        ['share_token'],
        unique=True
    )


def downgrade() -> None:
    """Remove only the pin and share columns and their index."""
    op.drop_index(
        op.f('ix_conversations_share_token'),
        table_name='conversations'
    )
    op.drop_column('conversations', 'shared_at')
    op.drop_column('conversations', 'share_token')
    op.drop_column('conversations', 'pinned')
