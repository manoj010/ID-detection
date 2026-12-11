"""Selfie checking is a module of its own: the superadmin says which users have it.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-11 17:00:00
"""

from alembic import op
import sqlalchemy as sa


revision = '0017'
down_revision = '0016'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('selfie_access', sa.Boolean(), server_default='0', nullable=False))


def downgrade() -> None:
    op.drop_column('users', 'selfie_access')
