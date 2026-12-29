import pytest

from loan_default import errors


@pytest.mark.parametrize(
    "error", [errors.InvalidInputError, errors.CleaningError,
              errors.SchemaMismatchError, errors.ArtifactLoadError]
)
def test_all_share_one_base(error):
    assert issubclass(error, errors.LoanDefaultError)


def test_invalid_input_names_field_and_row():
    error = errors.InvalidInputError("must be above 0", field="Credit_history_length", row=3)
    assert (str(error), error.field, error.row) == ("must be above 0", "Credit_history_length", 3)
