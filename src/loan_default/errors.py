"""Custom exceptions."""


class LoanDefaultError(Exception):
    """Base class for all errors raised by this package."""


class InvalidInputError(LoanDefaultError):
    """An applicant value is not usable. Names the field, and the row for batches."""

    def __init__(self, message: str, field: str | None = None, row: int | None = None):
        super().__init__(message)
        self.field = field
        self.row = row


class CleaningError(LoanDefaultError):
    """A blank value could not be filled."""


class SchemaMismatchError(LoanDefaultError):
    """The encoded columns are not the ones the model expects."""


class ArtifactLoadError(LoanDefaultError):
    """A model bundle is missing, incomplete, mixed, or built with other library versions."""


class ConfigError(LoanDefaultError):
    """A setting in .env is missing or wrong."""


class NotAllowedError(LoanDefaultError):
    """The request is complete but the loan rules do not allow it now."""


class NotFoundError(NotAllowedError):
    """There is no such application, loan or account."""
