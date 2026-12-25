"""add conversations and messages

Revision ID: f3a9c1b7e204
Revises: c8d4e2f6a1b9
Create Date: 2026-12-15 11:00:00.000000

Additive migration only. It creates the chatbot conversation tables:
conversations owned by a user within a company (optionally associated
with a customer database connection) and their immutable messages.
No existing tables are altered.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'f3a9c1b7e204'
down_revision: Union[str, Sequence[str], None] = 'c8d4e2f6a1b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create the conversations and messages tables and their indexes."""
    metadata_type = sa.JSON().with_variant(
        postgresql.JSONB(astext_type=sa.Text()),
        "postgresql"
    )

    op.create_table(
        'conversations',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('company_id', sa.Uuid(), nullable=False),
        sa.Column('database_connection_id', sa.Uuid(), nullable=True),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('summary', sa.Text(), nullable=True),
        sa.Column('summary_up_to_message_id', sa.Uuid(), nullable=True),
        sa.Column('summary_message_count', sa.Integer(), nullable=False),
        sa.Column('message_count', sa.Integer(), nullable=False),
        sa.Column('last_message_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('schema_fingerprint', sa.String(length=64), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ['company_id'],
            ['companies.id'],
            ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(
            ['database_connection_id'],
            ['database_connections.id'],
            ondelete='SET NULL'
        ),
        sa.ForeignKeyConstraint(
            ['user_id'],
            ['users.id'],
            ondelete='CASCADE'
        ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(
        op.f('ix_conversations_database_connection_id'),
        'conversations',
        ['database_connection_id'],
        unique=False
    )
    op.create_index(
        op.f('ix_conversations_company_id'),
        'conversations',
        ['company_id'],
        unique=False
    )
    op.create_index(
        op.f('ix_conversations_user_id'),
        'conversations',
        ['user_id'],
        unique=False
    )

    op.create_table(
        'messages',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('conversation_id', sa.Uuid(), nullable=False),
        sa.Column('role', sa.String(length=20), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('token_count', sa.Integer(), nullable=True),
        sa.Column('metadata', metadata_type, nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ['conversation_id'],
            ['conversations.id'],
            ondelete='CASCADE'
        ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(
        op.f('ix_messages_conversation_id'),
        'messages',
        ['conversation_id'],
        unique=False
    )
    op.create_index(
        op.f('ix_messages_conversation_id_created_at_id'),
        'messages',
        ['conversation_id', 'created_at', 'id'],
        unique=False
    )


def downgrade() -> None:
    """Drop only the conversations and messages tables and their indexes."""
    op.drop_index(
        op.f('ix_messages_conversation_id_created_at_id'),
        table_name='messages'
    )
    op.drop_index(
        op.f('ix_messages_conversation_id'),
        table_name='messages'
    )
    op.drop_table('messages')
    op.drop_index(
        op.f('ix_conversations_user_id'),
        table_name='conversations'
    )
    op.drop_index(
        op.f('ix_conversations_company_id'),
        table_name='conversations'
    )
    op.drop_index(
        op.f('ix_conversations_database_connection_id'),
        table_name='conversations'
    )
    op.drop_table('conversations')
