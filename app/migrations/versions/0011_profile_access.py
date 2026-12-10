"""Profile access grants and per-API custom rules.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-10 17:25:00
"""

from alembic import op
import sqlalchemy as sa


revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'profile_access',
        sa.Column('profile_id', sa.String(length=32), nullable=False),
        sa.Column('user_id', sa.String(length=32), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['profile_id'], ['profiles.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('profile_id', 'user_id'),
    )
    op.add_column('rules', sa.Column('profile_id', sa.String(length=32), nullable=True))
    op.create_index('ix_rules_profile_id', 'rules', ['profile_id'])


def downgrade() -> None:
    op.drop_index('ix_rules_profile_id', table_name='rules')
    op.drop_column('rules', 'profile_id')
    op.drop_table('profile_access')
