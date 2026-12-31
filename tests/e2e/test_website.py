"""The most important things people do on the website, from the first page to the end.

The tests run in this order and build on each other: the loan of the first one is repaid in the fourth.
"""
import httpx
import pytest
from recorder import PASSWORD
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


def fill_in_loan(me, amount, purpose, months, cibil, before_cibil=None):
    me.write("Loan amount", amount)
    me.pick("What is it for?", purpose)
    me.pick("Pay back in", months)
    if before_cibil:
        me.say(before_cibil)
    me.write("CIBIL score", cibil)


def test_customer_registers_and_gets_a_loan(record):
    me = record("01_customer_gets_a_loan")
    me.sees("Simple loans, clear terms")
    me.say("welcome")
    me.shot("first_page")

    me.say("register")
    me.menu("Register")
    me.say("contact")
    me.write("Email", "asha@example.com")
    me.write("Mobile number", "9876500001")
    me.write("Password", "12345678")
    me.say("about")
    me.set_date("Date of birth", "1994-08-15")
    me.pick("Home", "Own, with a home loan")
    me.say("work")
    me.write("Yearly income", 400000)
    me.write("Years in a job", 6)
    me.say("credit")
    me.write("Year of your first loan or credit card", 2017)
    me.tick("No")
    me.click("Continue")
    me.page.locator(".field .problem", has_text="password").wait_for()
    me.say("easy")
    me.look("This password is too easy to guess")
    me.shot("easy_password_refused")
    me.say("stronger")
    me.write("Password", PASSWORD)
    me.click("Continue")

    me.sees("Enter the code we sent to asha@example.com")
    me.say("code")
    me.write("Code from the email", me.code("asha@example.com"))
    me.shot("confirm_email")
    me.click("Create my account")
    me.sees("Your account is ready.")
    me.say("ready")
    me.shot("registered")
    me.say("log_in")
    me.click("Log in")
    me.log_in("asha@example.com")

    me.say("amount")
    fill_in_loan(me, 80000, "Education", "12 months", 780, before_cibil="cibil")
    me.shot("application")
    me.say("submit")
    me.look("Are these still correct?")
    me.click("Submit application")
    me.sees("Approved: please answer")
    me.sees("11% a year")
    me.say("offer")
    me.shot("offer")
    me.say("accept")
    me.click("Accept offer")
    me.say("sure")
    me.shot("accept_question")
    me.confirm("Accept the offer")
    me.sees("Preparing your money")
    me.say("preparing")
    me.shot("preparing_the_money")

    # Two days later the customer comes back. The old login has ended by then.
    me.say("later")
    me.log_out()
    me.days_later(2)
    me.log_in("asha@example.com")
    me.menu("My loans")
    me.sees("Money ready")
    me.say("money")
    me.shot("money_ready")
    me.click("Receive ₹80,000")
    me.confirm("Receive the money")
    me.sees("Your loan has started.")
    me.say("running")
    me.shot("loan_running")


def test_risky_application_is_rejected_by_the_model(record, registered):
    registered("vikram@example.com", "9876500002", employment_length=1, income=150000)
    me = record("02_risky_application_rejected")
    me.say("intro")
    me.log_in("vikram@example.com")
    me.say("amount")
    fill_in_loan(me, 35000, "Medical", "24 months", 560, before_cibil="cibil")
    me.look("Years in a job")
    me.shot("application")
    me.say("submit")
    me.click("Submit application")
    me.sees("Rejected")
    me.sees("You can apply again on")
    me.say("rejected")
    me.shot("rejected")
    me.say("wait")
    me.menu("Apply for a loan")
    me.sees("You can apply again on")
    me.shot("must_wait_30_days")


def test_team_reviews_a_high_income(record, registered):
    registered("meera@example.com", "9876500003", income=800000, employment_length=7, home_ownership="Own")
    me = record("03_team_review")
    me.say("intro")
    me.log_in("meera@example.com")
    me.say("amount")
    fill_in_loan(me, 240000, "Business", "36 months", 790, before_cibil="submit")
    me.click("Submit application")
    me.sees("Under review")
    me.say("waiting")
    me.shot("customer_waits")
    me.say("team")
    me.log_out()

    me.log_in("team@example.com")
    me.sees("Model's rough score")
    me.say("details")
    me.shot("team_sees_the_application")
    me.say("score")
    me.look("Model's rough score")
    me.say("limit")
    me.look("Amount to offer")
    me.say("approve")
    me.write("Amount to offer", 240000)
    me.click("Approve")
    me.say("sure")
    me.shot("approve_question")
    me.confirm("Make the offer")
    me.sees("offer made")
    me.say("made")
    me.shot("offer_made")
    me.say("customer")
    me.log_out()

    me.log_in("meera@example.com")
    me.menu("My loans")
    me.sees("Approved: please answer")
    me.sees("₹2,40,000")
    me.say("offer")
    me.shot("customer_has_the_offer")


def test_team_records_that_the_loan_is_repaid(record, engine):
    me = record("04_loan_repaid")
    me.say("intro")
    me.log_in("team@example.com")
    me.say("open")
    me.menu("Running loans")
    me.sees("asha@example.com")
    me.say("result")
    me.pick("What happened?", "Fully repaid")
    with engine.connect() as connection:
        started = connection.scalar(text("SELECT loan_start_date FROM loan_applications WHERE status = 'running'"))
    me.set_date("On which day?", started.isoformat())
    me.shot("record_the_result")
    me.say("save")
    me.click("Save the result")
    me.shot("question")
    me.confirm("Yes, save")
    me.sees('saved as "Fully repaid"')
    me.say("learn")
    me.shot("saved")
    me.say("customer")
    me.log_out()

    me.log_in("asha@example.com")
    me.menu("My loans")
    me.page.locator(".status", has_text="Repaid").wait_for()
    me.say("repaid")
    me.shot("customer_sees_repaid")


def test_admin_manages_accounts_and_sees_the_history(record):
    me = record("05_admin")
    me.say("intro")
    me.log_in("admin@example.com")
    me.say("create")
    me.menu("Team accounts")
    me.write("Team member's email", "kiran@example.com")
    me.write("Password", PASSWORD)
    me.shot("new_team_account")
    me.click("Create team account")
    me.sees("Team account kiran@example.com created.")
    me.say("created")

    me.say("change")
    me.menu("Change an account")
    me.write("Email or customer ID", "kiran@example.com")
    me.click("Switch off")
    me.confirm("Yes")
    me.sees("kiran@example.com can no longer log in.")
    me.say("off")
    me.shot("account_switched_off")

    me.say("history")
    me.menu("History")
    me.sees("Loan repaid")
    me.shot("history")
    me.say("review")
    me.look("Review approved")


def test_forgotten_password(record):
    new = "another made-up one"
    me = record("06_forgotten_password")
    me.say("intro")
    me.click("Forgot password?")
    me.say("email")
    me.write("Your registered email", "asha@example.com")
    me.shot("ask_for_a_code")
    me.click("Send the code")
    me.sees("a code is on its way")
    me.say("code")
    me.write("Code from the email", me.code("asha@example.com"))
    me.say("new")
    me.write("New password", new)
    me.write("Confirm new password", "another made-up two")
    me.click("Change password")
    me.sees("The two passwords do not match")
    me.say("different")
    me.look("The two passwords do not match")
    me.shot("passwords_do_not_match")
    me.say("corrected")
    me.write("Confirm new password", new)
    me.shot("new_password")
    me.click("Change password")
    me.sees("Your password is changed.")
    me.say("changed")
    me.shot("changed")
    me.say("log_in")
    me.log_in("asha@example.com", new)
    me.sees("Apply for a loan")
    me.say("done")


def test_page_on_a_phone(record):
    me = record("07_on_a_phone", phone=True)
    me.sees("Simple loans, clear terms")
    me.say("intro")
    me.shot("first_page")
    me.say("log_in")
    me.log_in("meera@example.com")
    me.menu("My loans")
    me.sees("Approved: please answer")
    me.say("offer")
    me.look("Accept offer")
    me.shot("offer")
    me.say("details")
    me.menu("My details")
    me.sees("Customer ID")
    me.shot("my_details")
    me.say("edit")
    me.look("Yearly income")
    me.say("end")
    wide = me.page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
    assert not wide, "The page is wider than the phone"
