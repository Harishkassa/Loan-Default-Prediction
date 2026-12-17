"""Register, log in, reset a password, see and edit the own profile, and create team accounts. Thin
routes only."""
import logging
import smtplib
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, HTTPException, Request, Response
from fastapi.security import OAuth2PasswordRequestForm

from loan_default import accounts
from loan_default.api.deps import (
    Admin,
    AnyUser,
    Customer,
    DatabaseEngine,
    DatabaseSession,
    LoginToEnd,
    Now,
    PageNumber,
)
from loan_default.api.errors import error_answer
from loan_default.api.rate_limit import limit_tries
from loan_default.auth.sessions import end_session, refresh_session, start_session
from loan_default.auth.tokens import create_token
from loan_default.database.customers import latest_profile
from loan_default.email_codes import send_registration_code, use_registration_code
from loan_default.history import read_history, record
from loan_default.password_reset import reset_password, send_reset_code
from loan_default.schemas import (
    AccountResponse,
    EmailCorrection,
    ForgotPasswordForm,
    HistoryResponse,
    MessageResponse,
    ProfileEdit,
    ProfileResponse,
    RefreshForm,
    RegisterForm,
    RegisterWithCode,
    ResetPasswordForm,
    TeamAccountForm,
    TokenResponse,
)

router = APIRouter()
_log = logging.getLogger(__name__)


@router.post(
    "/register/code", status_code=202, tags=["customer"], dependencies=[Depends(limit_tries)]
)
def send_code_to_register(
    request: Request, form: RegisterForm, engine: DatabaseEngine, now: Now
) -> MessageResponse:
    """Step 1: check the form and email a code. Nothing from the form is saved yet."""
    accounts.check_registration(form, now)
    send_mail = request.app.state.send_mail
    if send_mail is None:
        raise HTTPException(503, "Registration is not available right now")
    try:
        send_registration_code(engine, send_mail, form.email, now)
    except (OSError, smtplib.SMTPException) as error:
        _log.error("The registration email could not be sent: %s", type(error).__name__)
        raise HTTPException(
            503, "We could not send the email. Please check the address, or try again later"
        ) from None
    return MessageResponse(message="We sent a code to your email")


@router.post(
    "/register", status_code=201, tags=["customer"], dependencies=[Depends(limit_tries)]
)
def register(form: RegisterWithCode, session: DatabaseSession, now: Now) -> AccountResponse:
    """Step 2: the same form with the code. The answer has the new customer ID."""
    use_registration_code(session, form.email, form.code, now)
    return AccountResponse.model_validate(accounts.register_customer(session, form, now))


@router.post("/login", tags=["login"], dependencies=[Depends(limit_tries)])
def login(
    request: Request,
    response: Response,
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    session: DatabaseSession,
    now: Now,
) -> TokenResponse:
    """Username is the email or the customer ID.

    The access token works for 15 minutes; POST /session/refresh gives the next one. For that the
    answer also sets a cookie that scripts can't read.
    """
    user = accounts.log_in(session, form.username, form.password)
    if user is None:
        raise HTTPException(401, "Wrong email, customer ID or password")
    login, refresh_token = start_session(session, user.id, now)
    _set_cookie(request, response, refresh_token)
    return _tokens(request, response, user.id, login.id, now)


@router.post("/session/refresh", tags=["login"])
def refresh(
    request: Request,
    response: Response,
    form: RefreshForm,
    session: DatabaseSession,
    now: Now,
    refresh_token: Annotated[str, Cookie()] = "",
) -> TokenResponse:
    """The next access token. Ends after one hour without a refresh, or 12 hours after login."""
    result = refresh_session(session, form.session_id, refresh_token, now)
    if result is None:
        # Returned, not raised: raising would undo the ending of a stolen login.
        return error_answer(401, [(None, "Please log in again")], {"WWW-Authenticate": "Bearer"})
    user, next_token = result
    if next_token is not None:
        _set_cookie(request, response, next_token)
    return _tokens(request, response, user.id, form.session_id, now)


@router.post("/session/logout", tags=["login"])
def log_out(session_id: LoginToEnd, session: DatabaseSession, now: Now) -> MessageResponse:
    """Both tokens of this login stop working at once. Other logins stay."""
    end_session(session, session_id, now)
    return MessageResponse(message="You are logged out")


def _set_cookie(request: Request, response: Response, refresh_token: str) -> None:
    # Sent only to /session, only by our own page, and gone when the browser is closed.
    response.set_cookie(
        "refresh_token",
        refresh_token,
        path="/session",
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
    )


def _tokens(
    request: Request, response: Response, user_id: int, session_id: int, now: Now
) -> TokenResponse:
    response.headers["Cache-Control"] = "no-store"
    token = create_token(user_id, session_id, request.app.state.secret, now)
    return TokenResponse(access_token=token, session_id=session_id)


@router.post(
    "/forgot-password", status_code=202, tags=["login"], dependencies=[Depends(limit_tries)]
)
def forgot_password(
    request: Request, form: ForgotPasswordForm, later: BackgroundTasks, now: Now
) -> MessageResponse:
    """Email a one-time code. The answer is the same for an unknown email."""
    state = request.app.state
    if state.send_mail is None:
        raise HTTPException(503, "Password reset is not available right now")
    later.add_task(send_reset_code, state.engine, state.send_mail, form.email, now)
    return MessageResponse(message="If this email is registered, a code is on its way")


@router.post("/reset-password", tags=["login"], dependencies=[Depends(limit_tries)])
def set_new_password(
    form: ResetPasswordForm, session: DatabaseSession, now: Now
) -> MessageResponse:
    """The code works once, for 10 minutes. All earlier logins of this account end."""
    new_password = form.new_password.get_secret_value()
    reset_password(session, form.email, form.code, new_password, now)
    return MessageResponse(message="Your password is changed")


@router.get("/me", tags=["login"])
def me(user: AnyUser) -> AccountResponse:
    return AccountResponse.model_validate(user)


@router.get("/me/profile", tags=["customer"])
def my_profile(user: Customer, session: DatabaseSession) -> ProfileResponse:
    return ProfileResponse.model_validate(latest_profile(session, user.customer_id))


@router.patch("/me/profile", tags=["customer"])
def edit_my_profile(
    edit: ProfileEdit, user: Customer, session: DatabaseSession, now: Now
) -> ProfileResponse:
    """Send only what changed. The date of birth can be filled in once."""
    profile = accounts.edit_profile(session, user.customer_id, edit, now)
    return ProfileResponse.model_validate(profile)


@router.post("/team-accounts", status_code=201, tags=["admin"])
def create_team_account(
    form: TeamAccountForm, admin: Admin, session: DatabaseSession, now: Now
) -> AccountResponse:
    user = accounts.create_staff_account(
        session, form.email, form.password.get_secret_value(), "team"
    )
    record(session, admin.id, "team account created", user.email, now)
    return AccountResponse.model_validate(user)


@router.post("/email-corrections", tags=["admin"])
def correct_customer_email(
    form: EmailCorrection, admin: Admin, session: DatabaseSession, now: Now
) -> AccountResponse:
    """For a customer whose email is wrong. Make sure who is asking before using this."""
    return AccountResponse.model_validate(
        accounts.correct_email(session, form.account, form.new_email, admin.id, now)
    )


@router.get("/history", tags=["admin"])
def history(
    admin: Admin, session: DatabaseSession, response: Response, page: PageNumber = 1
) -> list[HistoryResponse]:
    """Who changed what, newest first."""
    rows, total = read_history(session, page)
    response.headers["X-Total-Count"] = str(total)
    return [HistoryResponse.from_entry(entry, email) for entry, email in rows]
