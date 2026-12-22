from datetime import date, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from loan_default import constants as c
from loan_default.errors import InvalidInputError
from loan_default.schemas import LoanForm
from loan_default.services import loan_rules as rules

TODAY = date(2026, 12, 17)


@pytest.mark.parametrize("cibil, rating, rate", [
    (900, "A", 7.5), (800, "A", 7.5), (799, "B", 11), (750, "B", 11), (749, "C", 13.5),
    (700, "C", 13.5), (650, "D", 15.3), (600, "E", 16.8), (550, "F", 18.4), (549, "G", 20.1),
    (300, "G", 20.1),
])
def test_cibil_gives_rating_and_rate(cibil, rating, rate):
    assert rules.rating_from_cibil(cibil) == rating
    assert c.INTEREST_RATES[rating] == rate


@pytest.mark.parametrize("defaults, limit", [(0, 12500), (1, 7500), (2, 5000), (3, 0), (7, 0)])
def test_loan_limit(defaults, limit):
    assert rules.loan_limit(50000, defaults) == limit


def test_loan_limit_is_never_rounded_up():
    assert rules.loan_limit(50003, 0) == 12500


@pytest.mark.parametrize("requested, defaults, amounts", [
    (40000, 0, [12500, 10000, 7500, 5000]),
    (40000, 1, [7500, 5000]),
    (40000, 2, [5000]),
    (40000, 3, []),
    (9000, 0, [9000, 7500, 5000]),  # never more than was asked for
    (7500, 1, [7500, 5000]),
    (3000, 0, [3000]),
])
def test_amounts_to_try(requested, defaults, amounts):
    assert rules.amounts_to_try(requested, 50000, defaults) == amounts


@pytest.mark.parametrize("born, age", [
    (date(2005, 12, 17), 21), (date(2005, 12, 18), None), (date(1926, 1, 1), 100),
    (date(1920, 1, 1), None), (None, None),
])
def test_applicant_age(born, age):
    if age is None:
        with pytest.raises(InvalidInputError) as error:
            rules.applicant_age(TODAY, born)
        assert error.value.field == "date_of_birth"
    else:
        assert rules.applicant_age(TODAY, born) == age


def test_birthday_on_29_february():
    assert rules.age_on(date(2026, 2, 28), date(2004, 2, 29)) == 21
    assert rules.age_on(date(2026, 3, 1), date(2004, 2, 29)) == 22


def test_employment_fits_age():
    rules.check_employment(7, 22)
    with pytest.raises(InvalidInputError):
        rules.check_employment(7.1, 22)


@pytest.mark.parametrize("year, never, expected", [
    (2018, False, 8), (2026, False, 0), (None, True, 0),
    (None, False, "error"), (2027, False, "error"), (1989, False, "error"),
])
def test_credit_history(year, never, expected):
    born = date(1990, 1, 1)
    if expected == "error":
        with pytest.raises(InvalidInputError):
            rules.credit_history_years(TODAY, born, year, never)
    else:
        assert rules.credit_history_years(TODAY, born, year, never) == expected


def test_seven_and_thirty_days():
    decided = datetime(2027, 1, 1, 10, tzinfo=timezone.utc)
    assert not rules.offer_expired(decided + timedelta(days=7, seconds=-1), decided)
    assert rules.offer_expired(decided + timedelta(days=7), decided)
    assert rules.may_apply_again_at(decided) == decided + timedelta(days=30)


def test_first_possible_default():
    # First instalment 1 February; 90 days late on 2 May; a default only after that.
    assert rules.first_possible_default(date(2027, 1, 1)) == date(2027, 5, 3)
    assert rules.add_months(date(2027, 1, 31), 1) == date(2027, 2, 28)
    assert rules.add_months(date(2027, 12, 15), 1) == date(2028, 1, 15)


def test_day_is_the_indian_day():
    assert rules.day_in_india(datetime(2026, 12, 31, 20, tzinfo=timezone.utc)) == date(2027, 1, 1)
    with pytest.raises(ValueError):
        rules.day_in_india(datetime(2026, 12, 31))


FORM = {"loan_amount": 10000, "loan_intent": "Education", "tenure_months": 12, "income": 50000,
        "employment_length": 5, "cibil_score": 780}


def test_good_form():
    assert LoanForm(**FORM).cibil_score == 780
    assert LoanForm(**{**FORM, "cibil_score": None, "no_cibil_score": True}).cibil_score is None


@pytest.mark.parametrize("changes", [
    {"cibil_score": None}, {"no_cibil_score": True}, {"cibil_score": 299}, {"cibil_score": 901},
    {"tenure_months": 18}, {"tenure_months": None}, {"income": 0}, {"income": 0.001},
    {"loan_amount": -1}, {"loan_amount": float("nan")}, {"employment_length": None},
    {"loan_intent": "Holiday"}, {"customer_id": "CUST_000001"}, {"interest_rate": 1},
])
def test_wrong_form_is_refused(changes):
    with pytest.raises(ValidationError):
        LoanForm(**{**FORM, **changes})


@pytest.mark.parametrize("income, defaults, cibil, limit", [
    (1000000, 0, 750, 350000), (500000, 0, 900, 175000),
    (499999, 0, 900, 124999),  # income too low
    (1000000, 0, 749, 250000), (1000000, 0, None, 250000),  # CIBIL too low or missing
    (1000000, 1, 900, 150000), (1000000, 2, 900, 100000), (1000000, 3, 900, 0),
])
def test_team_loan_limit(income, defaults, cibil, limit):
    assert rules.team_loan_limit(income, defaults, cibil) == limit
