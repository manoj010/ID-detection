"""The activity log, email links, and accounts waiting to confirm their address.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-11 18:00:00
"""

from alembic import op
import sqlalchemy as sa


revision = '0014'
down_revision = '0013'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('verify_pending', sa.Boolean(), server_default='0', nullable=False))
    op.create_table(
        'audit_events',
        sa.Column('id', sa.String(length=32), primary_key=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('actor', sa.String(length=191), nullable=False),
        sa.Column('action', sa.String(length=64), nullable=False),
        sa.Column('target', sa.String(length=191), nullable=False),
        sa.Column('detail', sa.JSON(), nullable=True),
        sa.Column('address', sa.String(length=64), nullable=True),
    )
    op.create_index('ix_audit_events_created_at', 'audit_events', ['created_at'])
    op.create_table(
        'email_tokens',
        sa.Column('token_hash', sa.String(length=64), primary_key=True),
        sa.Column('user_id', sa.String(length=32), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('kind', sa.String(length=8), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
    )
    op.create_index('ix_email_tokens_user_id', 'email_tokens', ['user_id'])


def downgrade() -> None:
    op.drop_table('email_tokens')
    op.drop_table('audit_events')
    op.drop_column('users', 'verify_pending')
