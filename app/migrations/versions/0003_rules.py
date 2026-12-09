"""Admin-set rules and instructions for the checks (rules table).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-09 14:30:00
"""

from alembic import op
import sqlalchemy as sa


revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'rules',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('builtin_key', sa.String(length=64), nullable=True),
        sa.Column('name', sa.String(length=191), nullable=False),
        sa.Column('kind', sa.String(length=8), nullable=False),
        sa.Column('doc_type', sa.String(length=64), nullable=True),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('field', sa.String(length=191), nullable=True),
        sa.Column('op', sa.String(length=24), nullable=True),
        sa.Column('pattern', sa.String(length=255), nullable=True),
        sa.Column('severity', sa.String(length=8), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False),
        sa.Column('created_by', sa.String(length=191), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('builtin_key'),
    )
    op.create_index(op.f('ix_rules_doc_type'), 'rules', ['doc_type'], unique=False)
    op.create_index(op.f('ix_rules_enabled'), 'rules', ['enabled'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_rules_enabled'), table_name='rules')
    op.drop_index(op.f('ix_rules_doc_type'), table_name='rules')
    op.drop_table('rules')
