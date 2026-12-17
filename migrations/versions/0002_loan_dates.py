"""loan dates: clear name for the start date, and no decision or outcome without its date

Revision: 0002
Previous: 0001
Created: 2026-12-17
"""
import sqlalchemy as sa
from alembic import op

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None

OFFER = ("source = 'csv' OR status NOT IN ('offered', 'running', 'repaid', 'defaulted')"
         " OR (offered_amount IS NOT NULL AND interest_rate IS NOT NULL{})")
STARTED = ("source = 'csv' OR status NOT IN ('running', 'repaid', 'defaulted')"
           " OR {} IS NOT NULL")


def upgrade() -> None:
    op.drop_constraint(op.f('ck_loan_applications_loan_accepted'), 'loan_applications', type_='check')
    op.alter_column('loan_applications', 'accepted_at', new_column_name='loan_start_date')
    # The calendar day in India, where the customers are.
    op.alter_column('loan_applications', 'loan_start_date', type_=sa.Date(),
                    postgresql_using="(loan_start_date AT TIME ZONE 'Asia/Kolkata')::date")
    op.create_check_constraint(
        op.f('ck_loan_applications_loan_started'), 'loan_applications',
        STARTED.format("loan_start_date"))
    replace_offer_rule(OFFER.format(""))
    op.create_check_constraint(
        op.f('ck_loan_applications_decided'), 'loan_applications',
        "source = 'csv' OR status = 'manual_review' OR decided_at IS NOT NULL")

    op.add_column('loan_outcomes', sa.Column('source', sa.String(length=10), nullable=True))
    op.execute("UPDATE loan_outcomes SET source = loan_applications.source"
               " FROM loan_applications WHERE loan_applications.id = application_id")
    op.alter_column('loan_outcomes', 'source', nullable=False)
    op.create_check_constraint(
        op.f('ck_loan_outcomes_source'), 'loan_outcomes', "source IN ('app', 'csv')")
    op.create_check_constraint(
        op.f('ck_loan_outcomes_outcome_date'), 'loan_outcomes',
        "source = 'csv' OR outcome_date IS NOT NULL")


def downgrade() -> None:
    op.drop_column('loan_outcomes', 'source')  # its two rules go with it
    op.drop_constraint(op.f('ck_loan_applications_decided'), 'loan_applications', type_='check')
    replace_offer_rule(OFFER.format(" AND decided_at IS NOT NULL"))
    op.drop_constraint(op.f('ck_loan_applications_loan_started'), 'loan_applications', type_='check')
    op.alter_column('loan_applications', 'loan_start_date', type_=sa.DateTime(timezone=True),
                    postgresql_using="loan_start_date::timestamp AT TIME ZONE 'Asia/Kolkata'")
    op.alter_column('loan_applications', 'loan_start_date', new_column_name='accepted_at')
    op.create_check_constraint(
        op.f('ck_loan_applications_loan_accepted'), 'loan_applications',
        STARTED.format("accepted_at"))


def replace_offer_rule(rule: str) -> None:
    name = op.f('ck_loan_applications_offer_complete')
    op.drop_constraint(name, 'loan_applications', type_='check')
    op.create_check_constraint(name, 'loan_applications', rule)
