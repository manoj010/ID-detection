"""Per-module minimum confidence for a "real" answer (confidence_rules table).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-09 15:30:00
"""

from alembic import op
import sqlalchemy as sa


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'confidence_rules',
        sa.Column('module', sa.String(length=16), nullable=False),
        sa.Column('min_confidence', sa.Float(), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False),
        sa.Column('updated_by', sa.String(length=191), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('module'),
    )


def downgrade() -> None:
    op.drop_table('confidence_rules')
