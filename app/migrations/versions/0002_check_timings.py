"""Per-stage timings on checks (docshield, docuguard, face, total).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-09 10:35:00
"""

from alembic import op
import sqlalchemy as sa


revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('checks', sa.Column('timings', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('checks', 'timings')
