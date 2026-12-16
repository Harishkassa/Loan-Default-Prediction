"""create the five tables

Revision: 0001
Previous: 
Created: 2026-12-17 04:32:21.628392
"""
import sqlalchemy as sa
from alembic import op

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Added by hand: Alembic does not write sequences. The old dataset takes 1 to 32416.
    op.execute(sa.schema.CreateSequence(sa.Sequence('customer_number_seq', start=32417)))
    op.create_table('customer_profiles',
    sa.Column('customer_id', sa.String(length=20), nullable=False),
    sa.Column('version', sa.Integer(), autoincrement=False, nullable=False),
    sa.Column('date_of_birth', sa.Date(), nullable=True),
    sa.Column('home_ownership', sa.String(length=20), nullable=False),
    sa.Column('employment_length', sa.Numeric(precision=4, scale=1, asdecimal=False), nullable=True),
    sa.Column('income', sa.Numeric(precision=14, scale=2, asdecimal=False), nullable=False),
    sa.Column('first_credit_year', sa.Integer(), nullable=True),
    sa.Column('never_had_credit', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('defaulted_before', sa.Boolean(), nullable=False),
    sa.Column('source', sa.String(length=10), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("customer_id ~ '^CUST_[0-9]{6,}$'", name=op.f('ck_customer_profiles_customer_id')),
    sa.CheckConstraint("home_ownership IN ('Rent', 'Mortgage', 'Own', 'Other')", name=op.f('ck_customer_profiles_home_ownership')),
    sa.CheckConstraint("source IN ('app', 'csv')", name=op.f('ck_customer_profiles_source')),
    sa.CheckConstraint('NOT (never_had_credit AND first_credit_year IS NOT NULL)', name=op.f('ck_customer_profiles_first_credit')),
    sa.CheckConstraint('employment_length >= 0', name=op.f('ck_customer_profiles_employment_length')),
    sa.CheckConstraint('income > 0', name=op.f('ck_customer_profiles_income')),
    sa.CheckConstraint('version >= 1', name=op.f('ck_customer_profiles_version')),
    sa.PrimaryKeyConstraint('customer_id', 'version', name=op.f('pk_customer_profiles'))
    )
    op.create_table('users',
    sa.Column('id', sa.Integer(), sa.Identity(always=False), nullable=False),
    sa.Column('email', sa.String(length=254), nullable=False),
    sa.Column('phone', sa.String(length=20), nullable=True),
    sa.Column('password_hash', sa.String(length=255), nullable=False),
    sa.Column('role', sa.String(length=10), nullable=False),
    sa.Column('customer_id', sa.String(length=20), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("(role = 'customer') = (customer_id IS NOT NULL)", name=op.f('ck_users_customer_id')),
    sa.CheckConstraint("role <> 'customer' OR phone IS NOT NULL", name=op.f('ck_users_customer_phone')),
    sa.CheckConstraint("role IN ('customer', 'team', 'admin')", name=op.f('ck_users_role')),
    sa.CheckConstraint('email = lower(email)', name=op.f('ck_users_email_lowercase')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_users')),
    sa.UniqueConstraint('customer_id', name=op.f('uq_users_customer_id')),
    sa.UniqueConstraint('email', name=op.f('uq_users_email')),
    sa.UniqueConstraint('phone', name=op.f('uq_users_phone'))
    )
    op.create_table('loan_applications',
    sa.Column('id', sa.Integer(), sa.Identity(always=False), nullable=False),
    sa.Column('customer_id', sa.String(length=20), nullable=False),
    sa.Column('profile_version', sa.Integer(), nullable=False),
    sa.Column('source', sa.String(length=10), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('age', sa.Integer(), nullable=False),
    sa.Column('income', sa.Numeric(precision=14, scale=2, asdecimal=False), nullable=False),
    sa.Column('home_ownership', sa.String(length=20), nullable=False),
    sa.Column('employment_length', sa.Numeric(precision=4, scale=1, asdecimal=False), nullable=True),
    sa.Column('loan_intent', sa.String(length=30), nullable=False),
    sa.Column('credit_history_length', sa.Integer(), nullable=False),
    sa.Column('cibil_score', sa.Integer(), nullable=True),
    sa.Column('internal_credit_rating', sa.String(length=1), nullable=True),
    sa.Column('interest_rate', sa.Numeric(precision=5, scale=2, asdecimal=False), nullable=True),
    sa.Column('past_defaults', sa.Integer(), nullable=False),
    sa.Column('tenure_months', sa.Integer(), nullable=True),
    sa.Column('requested_amount', sa.Numeric(precision=14, scale=2, asdecimal=False), nullable=False),
    sa.Column('offered_amount', sa.Numeric(precision=14, scale=2, asdecimal=False), nullable=True),
    sa.Column('loan_percent_income', sa.Numeric(precision=6, scale=2, asdecimal=False), nullable=True),
    sa.Column('applied_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('reviewed_by', sa.Integer(), nullable=True),
    sa.CheckConstraint("home_ownership IN ('Rent', 'Mortgage', 'Own', 'Other')", name=op.f('ck_loan_applications_home_ownership')),
    sa.CheckConstraint("internal_credit_rating IN ('A', 'B', 'C', 'D', 'E', 'F', 'G')", name=op.f('ck_loan_applications_internal_credit_rating')),
    sa.CheckConstraint("loan_intent IN ('Debtconsolidation', 'Education', 'Homeimprovement', 'Medical', 'Personal', 'Venture')", name=op.f('ck_loan_applications_loan_intent')),
    sa.CheckConstraint("source = 'csv' OR (age >= 21 AND employment_length IS NOT NULL AND tenure_months IS NOT NULL AND applied_at IS NOT NULL)", name=op.f('ck_loan_applications_new_application_complete')),
    sa.CheckConstraint("source = 'csv' OR status NOT IN ('offered', 'running', 'repaid', 'defaulted') OR (offered_amount IS NOT NULL AND interest_rate IS NOT NULL AND decided_at IS NOT NULL)", name=op.f('ck_loan_applications_offer_complete')),
    sa.CheckConstraint("source = 'csv' OR status NOT IN ('running', 'repaid', 'defaulted') OR accepted_at IS NOT NULL", name=op.f('ck_loan_applications_loan_accepted')),
    sa.CheckConstraint("source IN ('app', 'csv')", name=op.f('ck_loan_applications_source')),
    sa.CheckConstraint("status IN ('manual_review', 'offered', 'rejected', 'declined', 'expired', 'running', 'repaid', 'defaulted')", name=op.f('ck_loan_applications_status')),
    sa.CheckConstraint('cibil_score BETWEEN 300 AND 900', name=op.f('ck_loan_applications_cibil_score')),
    sa.CheckConstraint('credit_history_length >= 0', name=op.f('ck_loan_applications_credit_history_length')),
    sa.CheckConstraint('employment_length >= 0', name=op.f('ck_loan_applications_employment_length')),
    sa.CheckConstraint('income > 0', name=op.f('ck_loan_applications_income')),
    sa.CheckConstraint('interest_rate >= 0', name=op.f('ck_loan_applications_interest_rate')),
    sa.CheckConstraint('offered_amount > 0 AND offered_amount <= requested_amount', name=op.f('ck_loan_applications_offered_amount')),
    sa.CheckConstraint('past_defaults >= 0', name=op.f('ck_loan_applications_past_defaults')),
    sa.CheckConstraint('requested_amount > 0', name=op.f('ck_loan_applications_requested_amount')),
    sa.CheckConstraint('tenure_months IN (6, 12, 24, 36)', name=op.f('ck_loan_applications_tenure_months')),
    sa.ForeignKeyConstraint(['customer_id', 'profile_version'], ['customer_profiles.customer_id', 'customer_profiles.version'], name=op.f('fk_loan_applications_customer_id_profile_version')),
    sa.ForeignKeyConstraint(['reviewed_by'], ['users.id'], name=op.f('fk_loan_applications_reviewed_by')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_loan_applications'))
    )
    op.create_index(op.f('ix_loan_applications_customer_id'), 'loan_applications', ['customer_id'], unique=False)
    op.create_index('uq_loan_applications_one_open_per_customer', 'loan_applications', ['customer_id'], unique=True, postgresql_where=sa.text("status IN ('manual_review', 'offered', 'running')"))
    op.create_table('loan_outcomes',
    sa.Column('application_id', sa.Integer(), autoincrement=False, nullable=False),
    sa.Column('outcome', sa.String(length=10), nullable=False),
    sa.Column('outcome_date', sa.Date(), nullable=True),
    sa.Column('default_repaid_on', sa.Date(), nullable=True),
    sa.Column('recorded_by', sa.Integer(), nullable=True),
    sa.Column('recorded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("default_repaid_on IS NULL OR outcome = 'defaulted'", name=op.f('ck_loan_outcomes_default_repaid_on')),
    sa.CheckConstraint("outcome IN ('repaid', 'defaulted')", name=op.f('ck_loan_outcomes_outcome')),
    sa.ForeignKeyConstraint(['application_id'], ['loan_applications.id'], name=op.f('fk_loan_outcomes_application_id')),
    sa.ForeignKeyConstraint(['recorded_by'], ['users.id'], name=op.f('fk_loan_outcomes_recorded_by')),
    sa.PrimaryKeyConstraint('application_id', name=op.f('pk_loan_outcomes'))
    )
    op.create_table('predictions',
    sa.Column('id', sa.Integer(), sa.Identity(always=False), nullable=False),
    sa.Column('application_id', sa.Integer(), nullable=False),
    sa.Column('score', sa.Double(), nullable=False),
    sa.Column('recommendation', sa.String(length=10), nullable=False),
    sa.Column('threshold', sa.Double(), nullable=False),
    sa.Column('model_version', sa.String(length=50), nullable=False),
    sa.Column('indicative', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("recommendation IN ('approve', 'reject')", name=op.f('ck_predictions_recommendation')),
    sa.CheckConstraint('score BETWEEN 0 AND 1', name=op.f('ck_predictions_score')),
    sa.ForeignKeyConstraint(['application_id'], ['loan_applications.id'], name=op.f('fk_predictions_application_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_predictions'))
    )
    op.create_index(op.f('ix_predictions_application_id'), 'predictions', ['application_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_predictions_application_id'), table_name='predictions')
    op.drop_table('predictions')
    op.drop_table('loan_outcomes')
    op.drop_index('uq_loan_applications_one_open_per_customer', table_name='loan_applications', postgresql_where=sa.text("status IN ('manual_review', 'offered', 'running')"))
    op.drop_index(op.f('ix_loan_applications_customer_id'), table_name='loan_applications')
    op.drop_table('loan_applications')
    op.drop_table('users')
    op.drop_table('customer_profiles')
    op.execute(sa.schema.DropSequence(sa.Sequence('customer_number_seq')))
