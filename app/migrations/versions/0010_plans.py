"""Plans, per-user limits and the request log.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-10 18:00:00
"""

from alembic import op
import sqlalchemy as sa


revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None

COLUMNS = [('plan_id', sa.String(length=32)), ('plan_name', sa.String(length=191)), ('monthly_checks', sa.Integer()),
           ('max_apis', sa.Integer()), ('expires_at', sa.DateTime())]


def upgrade() -> None:
    for name, kind in COLUMNS:
        op.add_column('users', sa.Column(name, kind, nullable=True))
    op.add_column('users', sa.Column('must_change_password', sa.Boolean(), server_default='0', nullable=False))
    op.create_table(
        'plans',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('name', sa.String(length=191), nullable=False),
        sa.Column('monthly_checks', sa.Integer(), nullable=True),
        sa.Column('max_apis', sa.Integer(), nullable=True),
        sa.Column('trial_days', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name'),
    )
    op.create_table(
        'api_requests',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('owner_id', sa.String(length=32), nullable=True),
        sa.Column('profile_id', sa.String(length=32), nullable=True),
        sa.Column('profile_slug', sa.String(length=64), nullable=True),
        sa.Column('source', sa.String(length=8), nullable=False),
        sa.Column('units', sa.Integer(), nullable=False),
        sa.Column('status_code', sa.Integer(), nullable=False),
        sa.Column('error', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    for column in ('owner_id', 'profile_id', 'created_at'):
        op.create_index(f'ix_api_requests_{column}', 'api_requests', [column])


def downgrade() -> None:
    op.drop_table('api_requests')
    op.drop_table('plans')
    op.drop_column('users', 'must_change_password')
    for name, _ in COLUMNS:
        op.drop_column('users', name)
