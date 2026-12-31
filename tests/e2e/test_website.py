"""The most important things people do on the website, from the first page to the end.

The tests run in this order and build on each other: the loan of the first one is repaid in the fourth.
"""
import httpx
import pytest
from conftest import PASSWORD
from sqlalchemy import text

pytestmark = pytest.mark.usefixtures("staff")


@pytest.fixture
def registered(address, mails):
    """Register an invented customer without the page, for stories that begin after that."""
    def run(email, phone, **changes):
        form = {
            "email": email, "password": PASSWORD, "phone": phone, "date_of_birth": "1994-08-15",
            "home_ownership": "Rent", "employment_length": 3, "income": 300000,
            "first_credit_year": 2018, "defaulted_before": False, **changes,
        }
        assert httpx.post(f"{address}/register/code", json=form).status_code == 202
        code = mails[-1][2].split("code is ")[1].split(".")[0]
        assert httpx.post(f"{address}/register", json={**form, "code": code}).status_code == 201
    return run


def fill_in_loan(me, amount, purpose, months, cibil):
    me.write("Loan amount", amount)
    me.pick("What is it for?", purpose)
    me.pick("Pay back in", months)
    me.write("CIBIL score", cibil)


def test_customer_registers_and_gets_a_loan(record, engine):
    me = record("01_customer_gets_a_loan")
    me.sees("Simple loans, clear terms")
    me.shot("first_page")

    me.menu("Register")
    me.write("Email", "asha@example.com")
    me.write("Mobile number", "9876500001")
    me.write("Password", "12345678")
    me.page.get_by_label("Date of birth", exact=True).fill("1994-08-15")
    me.pick("Home", "Own, with a home loan")
    me.write("Yearly income", 400000)
    me.write("Years in a job", 6)
    me.write("Year of your first loan or credit card", 2017)
    me.tick("No")
    me.click("Continue")
    me.page.locator(".field .problem", has_text="password").wait_for()
    me.shot("easy_password_refused")
    me.write("Password", PASSWORD)
    me.click("Continue")

    me.sees("Enter the code we sent to asha@example.com")
    me.write("Code from the email", me.code())
    me.shot("confirm_email")
    me.click("Create my account")
    me.sees("Your account is ready.")
    me.shot("registered")
    me.click("Log in")
    me.log_in("asha@example.com")

    fill_in_loan(me, 80000, "Education", "12 months", 780)
    me.shot("application")
    me.click("Submit application")
    me.sees("Approved: please answer")
    me.sees("11% a year")
    me.shot("offer")
    me.click("Accept offer")
    me.shot("accept_question")
    me.confirm("Accept the offer")
    me.sees("Preparing your money")
    me.shot("preparing_the_money")

    # The money is ready two days after accepting. Those two days pass here.
    with engine.begin() as connection:
        changed = connection.execute(text(
            "UPDATE loan_applications SET applied_at = applied_at - interval '2 days',"
            " decided_at = decided_at - interval '2 days', accepted_at = accepted_at - interval '2 days'"
            " WHERE status = 'accepted'"
        ))
    assert changed.rowcount == 1
    me.page.reload()
    me.sees("Money ready")
    me.shot("money_ready")
    me.click("Receive ₹80,000")
    me.confirm("Receive the money")
    me.sees("Your loan has started.")
    me.shot("loan_running")


def test_risky_application_is_rejected_by_the_model(record, registered):
    registered("vikram@example.com", "9876500002", employment_length=1, income=150000)
    me = record("02_risky_application_rejected")
    me.log_in("vikram@example.com")
    fill_in_loan(me, 35000, "Medical", "24 months", 560)
    me.shot("application")
    me.click("Submit application")
    me.sees("Rejected")
    me.sees("You can apply again on")
    me.shot("rejected")
    me.menu("Apply for a loan")
    me.sees("You can apply again on")
    me.shot("must_wait_30_days")


def test_team_reviews_a_high_income(record, registered):
    registered("meera@example.com", "9876500003", income=800000, employment_length=7, home_ownership="Own")
    me = record("03_team_review")
    me.log_in("meera@example.com")
    fill_in_loan(me, 240000, "Business", "36 months", 790)
    me.click("Submit application")
    me.sees("Under review")
    me.shot("customer_waits")
    me.log_out()

    me.log_in("team@example.com")
    me.sees("Model's rough score")
    me.shot("team_sees_the_application")
    me.write("Amount to offer", 240000)
    me.click("Approve")
    me.shot("approve_question")
    me.confirm("Make the offer")
    me.sees("offer made")
    me.shot("offer_made")
    me.log_out()

    me.log_in("meera@example.com")
    me.menu("My loans")
    me.sees("Approved: please answer")
    me.sees("₹2,40,000")
    me.shot("customer_has_the_offer")


def test_team_records_that_the_loan_is_repaid(record, engine):
    me = record("04_loan_repaid")
    me.log_in("team@example.com")
    me.menu("Running loans")
    me.sees("asha@example.com")
    me.pick("What happened?", "Fully repaid")
    with engine.connect() as connection:
        started = connection.scalar(text("SELECT loan_start_date FROM loan_applications WHERE status = 'running'"))
    me.page.get_by_label("On which day?", exact=True).fill(started.isoformat())
    me.shot("record_the_result")
    me.click("Save the result")
    me.confirm("Yes, save")
    me.sees('saved as "Fully repaid"')
    me.shot("saved")
    me.log_out()

    me.log_in("asha@example.com")
    me.menu("My loans")
    me.page.locator(".status", has_text="Repaid").wait_for()
    me.shot("customer_sees_repaid")


def test_admin_manages_accounts_and_sees_the_history(record):
    me = record("05_admin")
    me.log_in("admin@example.com")
    me.menu("Team accounts")
    me.write("Team member's email", "kiran@example.com")
    me.write("Password", PASSWORD)
    me.shot("new_team_account")
    me.click("Create team account")
    me.sees("Team account kiran@example.com created.")

    me.menu("Change an account")
    me.write("Email or customer ID", "kiran@example.com")
    me.click("Switch off")
    me.confirm("Yes")
    me.sees("kiran@example.com can no longer log in.")
    me.shot("account_switched_off")

    me.menu("History")
    me.sees("Loan repaid")
    me.shot("history")


def test_forgotten_password(record):
    new = "another made-up one"
    me = record("06_forgotten_password")
    me.click("Forgot password?")
    me.write("Your registered email", "asha@example.com")
    me.shot("ask_for_a_code")
    me.click("Send the code")
    me.sees("a code is on its way")
    me.write("Code from the email", me.code())
    me.write("New password", new)
    me.shot("new_password")
    me.click("Change password")
    me.sees("Your password is changed.")
    me.shot("changed")
    me.log_in("asha@example.com", new)
    me.sees("Apply for a loan")


def test_page_on_a_phone(record):
    me = record("07_on_a_phone", width=390, height=844, is_mobile=True, has_touch=True)
    me.sees("Simple loans, clear terms")
    me.shot("first_page")
    me.log_in("meera@example.com")
    me.menu("My loans")
    me.sees("Approved: please answer")
    me.shot("offer")
    me.menu("My details")
    me.sees("Customer ID")
    me.shot("my_details")
    wide = me.page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
    assert not wide, "The page is wider than the phone"
