"""registration codes: an email must be confirmed before the account is created

Revision: 0004
Previous: 0003
Created: 2026-12-17
"""
import sqlalchemy as sa
from alembic import op

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'registration_codes',
        sa.Column('email', sa.String(length=254), nullable=False),
        sa.Column('code_hash', sa.String(length=255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('email', name=op.f('pk_registration_codes')),
    )


def downgrade() -> None:
    op.drop_table('registration_codes')
