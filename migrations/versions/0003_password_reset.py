"""password reset: one-time codes, and when a password was last changed

Revision: 0003
Previous: 0002
Created: 2026-12-17
"""
import sqlalchemy as sa
from alembic import op

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('password_changed_at', sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        'password_resets',
        sa.Column('user_id', sa.Integer(), autoincrement=False, nullable=False),
        sa.Column('code_hash', sa.String(length=255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_password_resets_user_id')),
        sa.PrimaryKeyConstraint('user_id', name=op.f('pk_password_resets')),
    )


def downgrade() -> None:
    op.drop_table('password_resets')
    op.drop_column('users', 'password_changed_at')
