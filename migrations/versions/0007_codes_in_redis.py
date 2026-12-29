"""codes sent by email are kept in Redis, so their two tables go away

Revision: 0007
Previous: 0006
Created: 2026-12-22
"""
import sqlalchemy as sa
from alembic import op

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_table('registration_codes')
    op.drop_table('password_resets')


def downgrade() -> None:
    op.create_table(
        'password_resets',
        sa.Column('user_id', sa.Integer(), autoincrement=False, nullable=False),
        sa.Column('code_hash', sa.String(length=255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_password_resets_user_id')),
        sa.PrimaryKeyConstraint('user_id', name=op.f('pk_password_resets')),
    )
    op.create_table(
        'registration_codes',
        sa.Column('email', sa.String(length=254), nullable=False),
        sa.Column('code_hash', sa.String(length=255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('email', name=op.f('pk_registration_codes')),
    )
