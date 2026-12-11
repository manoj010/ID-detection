"""What a user may do in a project: owner, reviewer or viewer.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-11 12:00:00
"""

from alembic import op
import sqlalchemy as sa


revision = '0012'
down_revision = '0011'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # everyone already assigned could do everything, so they stay owners
    op.add_column('profile_access', sa.Column('role', sa.String(length=8), nullable=False, server_default='owner'))


def downgrade() -> None:
    op.drop_column('profile_access', 'role')
