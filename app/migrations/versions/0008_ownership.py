"""An owner for each API (profile), and approval of users' reviews before they become training data.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-10 15:00:00
"""

from alembic import op
import sqlalchemy as sa


revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('profiles', sa.Column('owner_id', sa.String(length=32), nullable=True))
    op.create_index('ix_profiles_owner_id', 'profiles', ['owner_id'])
    op.add_column('checks', sa.Column('training_status', sa.String(length=16), nullable=True))
    op.create_index('ix_checks_training_status', 'checks', ['training_status'])


def downgrade() -> None:
    op.drop_index('ix_checks_training_status', table_name='checks')
    op.drop_column('checks', 'training_status')
    op.drop_index('ix_profiles_owner_id', table_name='profiles')
    op.drop_column('profiles', 'owner_id')
