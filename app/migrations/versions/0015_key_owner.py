"""Track which user created each project API key.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-11 12:45:00
"""

from alembic import op
import sqlalchemy as sa


revision = '0015'
down_revision = '0014'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('profile_keys', sa.Column('user_id', sa.String(length=32), nullable=True))
    op.add_column('profile_keys', sa.Column('created_by', sa.String(length=191), nullable=True))
    op.create_index('ix_profile_keys_user_id', 'profile_keys', ['user_id'])


def downgrade() -> None:
    op.drop_index('ix_profile_keys_user_id', table_name='profile_keys')
    op.drop_column('profile_keys', 'created_by')
    op.drop_column('profile_keys', 'user_id')
