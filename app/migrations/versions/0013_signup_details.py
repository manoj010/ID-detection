"""What a person gives when signing themselves up: company, phone and industry.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-11 15:00:00
"""

from alembic import op
import sqlalchemy as sa


revision = '0013'
down_revision = '0012'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('company', sa.String(length=191), nullable=True))
    op.add_column('users', sa.Column('phone', sa.String(length=32), nullable=True))
    op.add_column('users', sa.Column('industry', sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'industry')
    op.drop_column('users', 'phone')
    op.drop_column('users', 'company')
