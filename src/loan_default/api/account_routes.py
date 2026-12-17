"""Register, log in, see and edit the own profile, and create team accounts. Thin routes only."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import OAuth2PasswordRequestForm

from loan_default import accounts
from loan_default.api.deps import Admin, AnyUser, Customer, DatabaseSession, Now
from loan_default.api.rate_limit import limit_tries
from loan_default.auth.tokens import create_token
from loan_default.database.customers import latest_profile
from loan_default.schemas import (
    AccountResponse,
    ProfileEdit,
    ProfileResponse,
    RegisterForm,
    TeamAccountForm,
    TokenResponse,
)

router = APIRouter()


@router.post(
    "/register", status_code=201, tags=["customer"], dependencies=[Depends(limit_tries)]
)
def register(form: RegisterForm, session: DatabaseSession, now: Now) -> AccountResponse:
    """A new customer. The answer has their customer ID."""
    return AccountResponse.model_validate(accounts.register_customer(session, form, now))


@router.post("/login", tags=["login"], dependencies=[Depends(limit_tries)])
def login(
    request: Request,
    response: Response,
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    session: DatabaseSession,
    now: Now,
) -> TokenResponse:
    """Username is the email or the customer ID. The token is valid for one hour."""
    user = accounts.log_in(session, form.username, form.password)
    if user is None:
        raise HTTPException(401, "Wrong email, customer ID or password")
    response.headers["Cache-Control"] = "no-store"
    return TokenResponse(access_token=create_token(user.id, request.app.state.secret, now))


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
    form: TeamAccountForm, admin: Admin, session: DatabaseSession
) -> AccountResponse:
    user = accounts.create_staff_account(
        session, form.email, form.password.get_secret_value(), "team"
    )
    return AccountResponse.model_validate(user)
