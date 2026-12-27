"""device presence and rate limits shared between API instances

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('devices') as t:
        t.add_column(sa.Column('conn_id', sa.String(length=36), nullable=True))
        t.add_column(sa.Column('conn_seen_at', sa.DateTime(timezone=True), nullable=True))
        t.add_column(sa.Column('conn_health', sa.JSON(), nullable=True))
    op.create_table('rate_hits',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('key', sa.String(length=64), nullable=False),
        sa.Column('at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id', name='pk_rate_hits'))
    op.create_index('ix_rate_hits_key_at', 'rate_hits', ['key', 'at'])


def downgrade() -> None:
    op.drop_table('rate_hits')
    with op.batch_alter_table('devices') as t:
        t.drop_column('conn_health')
        t.drop_column('conn_seen_at')
        t.drop_column('conn_id')
