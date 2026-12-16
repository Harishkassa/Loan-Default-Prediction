import pytest
from pydantic import ValidationError

from loan_default.constants import INPUT_FIELDS, MAX_BATCH_SIZE
from loan_default.schemas import Applicant, BatchRequest

VALID = {
    "Age": 30, "Income": 50000, "Home_ownership": "Rent", "Employment_length": 5,
    "Loan_intent": "Education", "internal_credit_rating": "B", "Loan_amount": 10000,
    "Interest_rate": 10.5, "Loan_percent_income": 0.2, "Default": "N",
    "Credit_history_length": 4,
}


def test_fields_match_constants():
    assert tuple(Applicant.model_fields) == (*INPUT_FIELDS, "loan_reference")


def test_valid_applicant():
    assert Applicant(**VALID).model_dump(exclude={"loan_reference"}) == VALID


@pytest.mark.parametrize("field", ["Employment_length", "Interest_rate", "Loan_percent_income"])
def test_blank_allowed(field):
    assert getattr(Applicant(**{**VALID, field: None}), field) is None
    assert getattr(Applicant(**{k: v for k, v in VALID.items() if k != field}), field) is None


@pytest.mark.parametrize("field, value", [
    ("Age", 17), ("Age", 101), ("Age", None),
    ("Income", 0), ("Income", float("nan")), ("Income", float("inf")),
    ("Home_ownership", "RENT"), ("Employment_length", -1),
    ("Loan_intent", "Holiday"), ("internal_credit_rating", "H"),
    ("Loan_amount", 0), ("Interest_rate", -1), ("Loan_percent_income", -0.1),
    ("Default", "Maybe"), ("Credit_history_length", 0),
    ("Intrest_rate", 10.5),  # misspelled name
])
def test_bad_value_names_the_field(field, value):
    with pytest.raises(ValidationError) as caught:
        Applicant(**{**VALID, field: value})
    assert [e["loc"] for e in caught.value.errors()] == [(field,)]


@pytest.mark.parametrize("age, years, ok", [
    (22, 7, True), (22, 7.5, False), (22, 50, False), (22, 123, False), (22, None, True),
])
def test_employment_length_must_fit_age(age, years, ok):
    values = {**VALID, "Age": age, "Employment_length": years}
    if ok:
        assert Applicant(**values).Employment_length == years
    else:
        with pytest.raises(ValidationError, match="Age minus 15") as caught:
            Applicant(**values)
        assert [e["loc"] for e in caught.value.errors()] == [("Employment_length",)]


def test_batch_error_names_the_row():
    with pytest.raises(ValidationError) as caught:
        BatchRequest(applicants=[VALID, {**VALID, "Age": 5}])
    assert caught.value.errors()[0]["loc"] == ("applicants", 1, "Age")


@pytest.mark.parametrize("size, ok", [(0, False), (1, True), (MAX_BATCH_SIZE, True),
                                      (MAX_BATCH_SIZE + 1, False)])
def test_batch_size_limits(size, ok):
    if ok:
        assert len(BatchRequest(applicants=[VALID] * size).applicants) == size
    else:
        with pytest.raises(ValidationError):
            BatchRequest(applicants=[VALID] * size)
