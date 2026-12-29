"""Passwords are stored only as Argon2 hashes, which cannot be turned back into the password."""
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from loan_default.errors import InvalidInputError

# Compared after undoing the usual tricks, so "P@ssw0rd123" is found as "password".
TOO_COMMON = frozenset("""
    password passwords mypassword newpassword qwerty qwertyuiop qwertyui asdfghjk asdfghjkl zxcvbnm
    qazwsx qazwsxedc qwerasdf abcdef abcdefgh abcdefghi abc abcd aabbcc iloveyou loveyou welcome
    letmein admin administrator superadmin root login user guest test testing demo default secret
    changeme changeit computer internet football cricket baseball superman batman pokemon dragon
    monkey sunshine princess master shadow michael jordan hello helloworld whatever trustno
    starwars freedom india indian bharat hindustan jaihind krishna ganesh loan loanportal bank
    banking money customer google facebook samsung
""".split())  # noqa: SIM905
_TRICKS = str.maketrans("@4013$5!7", "aaoiessit")

_hasher = PasswordHasher()


def check_password(
    password: str, *personal: str | None, field: str = "password"
) -> None:
    """Refuse a password that is easy to guess. `personal` = the email and the phone number.

    The length is checked by the form. Capital letters and symbols are not demanded: people then
    write "Password@1", which is weaker than a few ordinary words.
    """
    lower = password.lower()
    letters = lower.rstrip("0123456789!@#$%^&*._- ").translate(_TRICKS)
    if letters in TOO_COMMON or lower.isdigit() or len(set(lower)) < 4:
        raise InvalidInputError(
            "This password is too easy to guess. Please choose another", field=field
        )
    for detail in personal:
        name = (detail or "").split("@")[0].lower()
        if len(name) >= 4 and name in lower:
            raise InvalidInputError(
                "Please don't use your email or phone number in the password", field=field
            )


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False
