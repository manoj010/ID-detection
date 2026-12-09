"""Profiles: use cases with their own settings and API keys.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-09 20:00:00
"""

from alembic import op
import sqlalchemy as sa


revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'profiles',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('slug', sa.String(length=64), nullable=False),
        sa.Column('name', sa.String(length=191), nullable=False),
        sa.Column('is_default', sa.Boolean(), nullable=False),
        sa.Column('overrides', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('slug'),
    )
    op.create_table(
        'profile_keys',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('profile_id', sa.String(length=32), nullable=False),
        sa.Column('key_hash', sa.String(length=64), nullable=False),
        sa.Column('prefix', sa.String(length=12), nullable=False),
        sa.Column('label', sa.String(length=191), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('last_used_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['profile_id'], ['profiles.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('key_hash'),
    )
    op.create_index('ix_profile_keys_profile_id', 'profile_keys', ['profile_id'])
    op.add_column('checks', sa.Column('profile_id', sa.String(length=32), nullable=True))
    op.add_column('checks', sa.Column('profile_slug', sa.String(length=64), nullable=True))
    op.create_index('ix_checks_profile_id', 'checks', ['profile_id'])


def downgrade() -> None:
    op.drop_index('ix_checks_profile_id', table_name='checks')
    op.drop_column('checks', 'profile_slug')
    op.drop_column('checks', 'profile_id')
    op.drop_table('profile_keys')
    op.drop_table('profiles')
