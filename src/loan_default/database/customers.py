"""Read a customer's details and save new versions of them."""
from sqlalchemy import func, inspect, select
from sqlalchemy.orm import Session

from loan_default.database.tables import CustomerProfile
from loan_default.errors import NotAllowedError


def lock_customer(session: Session, customer_id: str) -> None:
    """Two requests of the same customer wait for each other until the first one commits."""
    session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(customer_id, 0))))


def latest_profile(session: Session, customer_id: str) -> CustomerProfile:
    profile = session.scalars(
        select(CustomerProfile)
        .where(CustomerProfile.customer_id == customer_id)
        .order_by(CustomerProfile.version.desc())
        .limit(1)
    ).first()
    if profile is None:
        raise NotAllowedError("This customer does not exist")
    return profile


def save_next_version(session: Session, profile: CustomerProfile, **changes) -> CustomerProfile:
    """Save the profile with these changes as a new version; the old one stays.

    If nothing is different, no version is made. Call lock_customer first.
    """
    if all(getattr(profile, name) == value for name, value in changes.items()):
        return profile
    copied = {
        column.key: getattr(profile, column.key)
        for column in inspect(CustomerProfile).column_attrs
        if column.key != "created_at"
    }
    newer = CustomerProfile(
        **{**copied, **changes, "version": profile.version + 1, "source": "app"}
    )
    session.add(newer)
    session.flush()
    return newer
