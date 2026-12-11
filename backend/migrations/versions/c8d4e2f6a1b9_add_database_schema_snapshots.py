"""add database schema snapshots

Revision ID: c8d4e2f6a1b9
Revises: b3f1a9c2d7e4
Create Date: 2026-12-11 12:00:00.000000

Additive migration only. It stores structural schema metadata (never customer
rows or credentials) for each customer database connection.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'c8d4e2f6a1b9'
down_revision: Union[str, Sequence[str], None] = 'b3f1a9c2d7e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create the schema snapshot table and its indexes."""
    metadata_type = sa.JSON().with_variant(
        postgresql.JSONB(astext_type=sa.Text()),
        "postgresql"
    )

    op.create_table(
        'database_schema_snapshots',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('connection_id', sa.Uuid(), nullable=False),
        sa.Column('company_id', sa.Uuid(), nullable=False),
        sa.Column('fingerprint', sa.String(length=64), nullable=False),
        sa.Column('schema_version', sa.Integer(), nullable=False),
        sa.Column('metadata', metadata_type, nullable=False),
        sa.Column('last_introspected_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ['company_id'],
            ['companies.id'],
            ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(
            ['connection_id'],
            ['database_connections.id'],
            ondelete='CASCADE'
        ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(
        op.f('ix_database_schema_snapshots_connection_id'),
        'database_schema_snapshots',
        ['connection_id'],
        unique=True
    )
    op.create_index(
        op.f('ix_database_schema_snapshots_company_id'),
        'database_schema_snapshots',
        ['company_id'],
        unique=False
    )


def downgrade() -> None:
    """Drop only the table added by this migration."""
    op.drop_index(
        op.f('ix_database_schema_snapshots_company_id'),
        table_name='database_schema_snapshots'
    )
    op.drop_index(
        op.f('ix_database_schema_snapshots_connection_id'),
        table_name='database_schema_snapshots'
    )
    op.drop_table('database_schema_snapshots')
