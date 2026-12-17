"""money step: an accepted loan starts only when the customer receives the money

Revision: 0005
Previous: 0004
Created: 2026-12-17
"""
import sqlalchemy as sa
from alembic import op

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None

TABLE = 'loan_applications'
OPEN_INDEX = 'uq_loan_applications_one_open_per_customer'
OLD = ("'manual_review', 'offered', 'rejected', 'declined', 'expired', 'running', 'repaid',"
       " 'defaulted'")
NEW = ("'manual_review', 'offered', 'rejected', 'declined', 'expired', 'accepted', 'cancelled',"
       " 'running', 'repaid', 'defaulted'")


def upgrade() -> None:
    op.add_column(TABLE, sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=True))
    replace_rules(NEW, "'offered', 'accepted', 'running'")
    op.create_check_constraint(
        op.f('ck_loan_applications_accepted'), TABLE,
        "status <> 'accepted' OR accepted_at IS NOT NULL")


def downgrade() -> None:
    # PostgreSQL refuses this while a loan is accepted or cancelled: the old rules don't know them.
    op.drop_constraint(op.f('ck_loan_applications_accepted'), TABLE, type_='check')
    replace_rules(OLD, "'offered', 'running'")
    op.drop_column(TABLE, 'accepted_at')


def replace_rules(statuses: str, with_offer: str) -> None:
    """`with_offer` = the open statuses that already have an offered amount."""
    for name, rule in (
        ('status', f"status IN ({statuses})"),
        ('offer_complete', f"source = 'csv' OR status NOT IN ({with_offer}, 'repaid', 'defaulted')"
                           " OR (offered_amount IS NOT NULL AND interest_rate IS NOT NULL)"),
    ):
        full_name = op.f(f'ck_loan_applications_{name}')
        op.drop_constraint(full_name, TABLE, type_='check')
        op.create_check_constraint(full_name, TABLE, rule)
    op.drop_index(OPEN_INDEX, table_name=TABLE)
    op.create_index(OPEN_INDEX, TABLE, ['customer_id'], unique=True,
                    postgresql_where=sa.text(f"status IN ('manual_review', {with_offer})"))
