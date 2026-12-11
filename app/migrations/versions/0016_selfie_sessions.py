"""Selfie sessions: a one-time link to take a live selfie, optionally compared with an ID.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-11 15:00:00
"""

from alembic import op
import sqlalchemy as sa


revision = '0016'
down_revision = '0015'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'selfie_sessions',
        sa.Column('id', sa.String(length=32), primary_key=True),
        sa.Column('token_hash', sa.String(length=64), nullable=False, unique=True),
        sa.Column('profile_id', sa.String(length=32), nullable=False),
        sa.Column('user_id', sa.String(length=32), nullable=True),
        sa.Column('source', sa.String(length=16), nullable=False),
        sa.Column('mode', sa.String(length=8), nullable=False),
        sa.Column('external_ref', sa.String(length=191), nullable=False),
        sa.Column('id_doc_type', sa.String(length=64), nullable=True),
        sa.Column('challenge', sa.String(length=8), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        sa.Column('liveness', sa.JSON(), nullable=True),
        sa.Column('selfie_check_id', sa.String(length=32), nullable=True),
        sa.Column('id_check_id', sa.String(length=32), nullable=True),
        sa.Column('callback_url', sa.String(length=2048), nullable=True),
        sa.Column('callback_status', sa.String(length=255), nullable=True),
        sa.Column('return_url', sa.String(length=2048), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
    )
    op.create_index('ix_selfie_sessions_profile_id', 'selfie_sessions', ['profile_id'])
    op.create_index('ix_selfie_sessions_selfie_check_id', 'selfie_sessions', ['selfie_check_id'])


def downgrade() -> None:
    op.drop_table('selfie_sessions')
