"""The tables. Rules and reasons: docs/Loan_Default_Customer_Flow.md, sections 3 and 4.

The database refuses values that can never be right (a second open loan, an unknown status).
Rules that need a calculation, such as the loan limit, belong to the loan rules (step 8).
"""
from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Double,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    MetaData,
    Numeric,
    Sequence,
    String,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from loan_default.constants import (
    CREDIT_RATING_VALUES,
    HOME_OWNERSHIP_VALUES,
    LOAN_INTENT_VALUES,
    MAX_CIBIL,
    MIN_APPLICANT_AGE,
    MIN_CIBIL,
    TENURES,
)

ROLES = ("customer", "team", "admin")
SOURCES = ("app", "csv")  # csv = imported from the old dataset
STATUSES = (
    "manual_review", "offered", "rejected", "declined", "expired", "accepted", "cancelled",
    "running", "repaid", "defaulted",
)
# A customer can have only one application in any of these.
OPEN_STATUSES = ("manual_review", "offered", "accepted", "running")
OUTCOMES = ("repaid", "defaulted")

# The old dataset takes CUST_000001 to CUST_032416.
FIRST_NEW_CUSTOMER_NUMBER = 32417


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "pk": "pk_%(table_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_N_name)s",
    })


customer_numbers = Sequence(
    "customer_number_seq", start=FIRST_NEW_CUSTOMER_NUMBER, metadata=Base.metadata
)


def format_customer_id(number: int) -> str:
    return f"CUST_{number:06d}"


def new_customer_id(session: Session) -> str:
    """The next free ID. Two customers registering at once never get the same one."""
    return format_customer_id(session.scalar(customer_numbers))


def _one_of(column: str, values: tuple) -> CheckConstraint:
    allowed = ", ".join(repr(value) for value in values)
    return CheckConstraint(f"{column} IN ({allowed})", name=column)


def _money() -> Numeric:
    """Stored exactly, read as float because the model works with floats."""
    return Numeric(14, 2, asdecimal=False)


def _now() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


class CustomerProfile(Base):
    """One version of a customer's details. An edit adds the next version; old ones stay."""

    __tablename__ = "customer_profiles"

    customer_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    date_of_birth: Mapped[date | None]  # blank for old customers until they first apply
    home_ownership: Mapped[str] = mapped_column(String(20))
    employment_length: Mapped[float | None] = mapped_column(Numeric(4, 1, asdecimal=False))
    income: Mapped[float] = mapped_column(_money())
    first_credit_year: Mapped[int | None]
    never_had_credit: Mapped[bool] = mapped_column(server_default=text("false"))
    defaulted_before: Mapped[bool]  # the customer's own answer, or Default = Y in the old dataset
    source: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = _now()

    __table_args__ = (
        CheckConstraint("customer_id ~ '^CUST_[0-9]{6,}$'", name="customer_id"),
        CheckConstraint("version >= 1", name="version"),
        CheckConstraint("income > 0", name="income"),
        CheckConstraint("employment_length >= 0", name="employment_length"),
        CheckConstraint(
            "NOT (never_had_credit AND first_credit_year IS NOT NULL)", name="first_credit"
        ),
        _one_of("home_ownership", HOME_OWNERSHIP_VALUES),
        _one_of("source", SOURCES),
    )


class User(Base):
    """A login. Kept apart from the loan data."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    phone: Mapped[str | None] = mapped_column(String(20), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))  # never the password itself
    role: Mapped[str] = mapped_column(String(10))
    # No foreign key: customer_profiles has several rows per customer.
    customer_id: Mapped[str | None] = mapped_column(String(20), unique=True)
    created_at: Mapped[datetime] = _now()
    # Logins from before this moment no longer work. Blank = never reset.
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        CheckConstraint("(role = 'customer') = (customer_id IS NOT NULL)", name="customer_id"),
        CheckConstraint("role <> 'customer' OR phone IS NOT NULL", name="customer_phone"),
        _one_of("role", ROLES),
    )


class LoginSession(Base):
    """One login. Its tokens stop working when it is ended (auth/sessions.py)."""

    __tablename__ = "login_sessions"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    refresh_hash: Mapped[str] = mapped_column(String(64))  # never the token itself
    previous_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    refreshed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class HistoryEntry(Base):
    """Who changed what (history.py). Rows are only added."""

    __tablename__ = "history"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))  # blank = a script
    action: Mapped[str] = mapped_column(String(40))
    subject: Mapped[str] = mapped_column(String(254))  # a customer ID or an email
    details: Mapped[str | None] = mapped_column(String(600))
    happened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PasswordReset(Base):
    """The latest unused reset code of a user. It is deleted when it is used."""

    __tablename__ = "password_resets"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), primary_key=True, autoincrement=False
    )
    code_hash: Mapped[str] = mapped_column(String(255))  # never the code itself
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RegistrationCode(Base):
    """The latest unused code of someone who is registering. Deleted when used or expired."""

    __tablename__ = "registration_codes"

    email: Mapped[str] = mapped_column(String(254), primary_key=True)
    code_hash: Mapped[str] = mapped_column(String(255))  # never the code itself
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LoanApplication(Base):
    """One application, with a copy of the details used, so later profile edits don't change it."""

    __tablename__ = "loan_applications"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    customer_id: Mapped[str] = mapped_column(String(20))
    profile_version: Mapped[int]
    source: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20))

    # Details used. Blanks are allowed for old loans, exactly as they are in the dataset.
    age: Mapped[int]
    income: Mapped[float] = mapped_column(_money())
    home_ownership: Mapped[str] = mapped_column(String(20))
    employment_length: Mapped[float | None] = mapped_column(Numeric(4, 1, asdecimal=False))
    loan_intent: Mapped[str] = mapped_column(String(30))
    credit_history_length: Mapped[int]
    cibil_score: Mapped[int | None]  # blank = the customer has none
    internal_credit_rating: Mapped[str | None] = mapped_column(String(1))
    interest_rate: Mapped[float | None] = mapped_column(Numeric(5, 2, asdecimal=False))
    past_defaults: Mapped[int]
    tenure_months: Mapped[int | None]
    requested_amount: Mapped[float] = mapped_column(_money())
    offered_amount: Mapped[float | None] = mapped_column(_money())
    loan_percent_income: Mapped[float | None] = mapped_column(Numeric(6, 2, asdecimal=False))

    # Dates stay blank for old loans: the dataset has none.
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The customer said yes to the offer. The money is ready two days later.
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The day the customer received the money. Instalments and the 12-month retraining rule count
    # from it; the end date is this plus tenure_months, so it is not stored.
    loan_start_date: Mapped[date | None]
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))

    __table_args__ = (
        # An application always belongs to a profile version that exists.
        ForeignKeyConstraint(
            ["customer_id", "profile_version"],
            ["customer_profiles.customer_id", "customer_profiles.version"],
        ),
        Index(
            "uq_loan_applications_one_open_per_customer",
            "customer_id",
            unique=True,
            postgresql_where=text(f"status IN {OPEN_STATUSES}"),
        ),
        Index(None, "customer_id"),
        CheckConstraint("income > 0", name="income"),
        CheckConstraint("requested_amount > 0", name="requested_amount"),
        CheckConstraint(
            "offered_amount > 0 AND offered_amount <= requested_amount", name="offered_amount"
        ),
        CheckConstraint("employment_length >= 0", name="employment_length"),
        CheckConstraint("credit_history_length >= 0", name="credit_history_length"),
        CheckConstraint("interest_rate >= 0", name="interest_rate"),
        CheckConstraint("past_defaults >= 0", name="past_defaults"),
        CheckConstraint(f"cibil_score BETWEEN {MIN_CIBIL} AND {MAX_CIBIL}", name="cibil_score"),
        CheckConstraint(
            f"source = 'csv' OR (age >= {MIN_APPLICANT_AGE} AND employment_length IS NOT NULL"
            " AND tenure_months IS NOT NULL AND applied_at IS NOT NULL)",
            name="new_application_complete",
        ),
        CheckConstraint(
            "source = 'csv' OR status NOT IN ('offered', 'accepted', 'running', 'repaid', 'defaulted')"
            " OR (offered_amount IS NOT NULL AND interest_rate IS NOT NULL)",
            name="offer_complete",
        ),
        # The 7-day offer and the 30-day wait after a rejection count from decided_at.
        CheckConstraint(
            "source = 'csv' OR status = 'manual_review' OR decided_at IS NOT NULL", name="decided"
        ),
        CheckConstraint(
            "source = 'csv' OR status NOT IN ('running', 'repaid', 'defaulted')"
            " OR loan_start_date IS NOT NULL",
            name="loan_started",
        ),
        CheckConstraint("status <> 'accepted' OR accepted_at IS NOT NULL", name="accepted"),
        _one_of("tenure_months", TENURES),
        _one_of("home_ownership", HOME_OWNERSHIP_VALUES),
        _one_of("loan_intent", LOAN_INTENT_VALUES),
        _one_of("internal_credit_rating", CREDIT_RATING_VALUES),
        _one_of("source", SOURCES),
        _one_of("status", STATUSES),
    )


class PredictionRecord(Base):
    """What the model said. Never used as a real outcome."""

    __tablename__ = "predictions"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("loan_applications.id"), index=True)
    score: Mapped[float] = mapped_column(Double)
    recommendation: Mapped[str] = mapped_column(String(10))
    threshold: Mapped[float] = mapped_column(Double)
    model_version: Mapped[str] = mapped_column(String(50))
    # True = the rough score shown to the team in manual review; it decides nothing.
    indicative: Mapped[bool] = mapped_column(server_default=text("false"))
    created_at: Mapped[datetime] = _now()

    __table_args__ = (
        CheckConstraint("score BETWEEN 0 AND 1", name="score"),
        _one_of("recommendation", ("approve", "reject")),
    )


class LoanOutcome(Base):
    """What really happened to a loan. Entered by the team, never taken from a prediction."""

    __tablename__ = "loan_outcomes"

    application_id: Mapped[int] = mapped_column(
        ForeignKey("loan_applications.id"), primary_key=True, autoincrement=False
    )
    source: Mapped[str] = mapped_column(String(10))  # same as the application's
    outcome: Mapped[str] = mapped_column(String(10))
    outcome_date: Mapped[date | None]  # blank only for old loans
    # Blank on a default = still unpaid. Old dataset loans are blank too, but count as finished.
    default_repaid_on: Mapped[date | None]
    recorded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    recorded_at: Mapped[datetime] = _now()

    __table_args__ = (
        CheckConstraint(
            "default_repaid_on IS NULL OR outcome = 'defaulted'", name="default_repaid_on"
        ),
        CheckConstraint("source = 'csv' OR outcome_date IS NOT NULL", name="outcome_date"),
        _one_of("source", SOURCES),
        _one_of("outcome", OUTCOMES),
    )
