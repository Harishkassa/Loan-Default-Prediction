"""What the voice says in the videos. Each line is spoken while its step happens on the page.

The lines are also the subtitles, word for word. test_website.py names them: me.say("offer").
After a change, make the voice and the videos again (see narrate.py).
"""

SCRIPT = {
    "01_customer_gets_a_loan": {
        "welcome": "Welcome to the Loan Portal. Let's follow one customer, from registration to receiving the money.",
        "register": "Asha is new here, so she opens the Register page.",
        "contact": "First, she enters her email, her mobile number, and a password.",
        "about": "Next come her date of birth and her home.",
        "work": "She adds her yearly income, and how long she has worked.",
        "credit": "Then the year of her first loan or credit card. She has never failed to repay a loan.",
        "easy": "But her password is too easy to guess, so the app refuses it.",
        "stronger": "She chooses a stronger one, and continues.",
        "code": "The app sends a code to her email. It works once, for five minutes.",
        "ready": "Her account is ready, and she gets a customer ID.",
        "log_in": "Now she logs in.",
        "amount": "She asks for ₹80,000 for education, and wants to repay it in twelve months.",
        "cibil": "Her CIBIL score is 780. It decides the interest rate.",
        "submit": "She checks her details, and submits the application.",
        "offer": "The machine learning model scores the risk at once. The loan is approved, at 11% interest.",
        "accept": "She has seven days to decide. Asha accepts the offer.",
        "sure": "The app asks once more, to be sure.",
        "preparing": "The money will be ready in two days. Until she receives it, she can still cancel.",
        "later": "For this demo, we jump ahead two days. Asha logs in again.",
        "money": "The money is ready. She receives it, and confirms.",
        "running": "The loan has started, and it is now running.",
    },
    "02_risky_application_rejected": {
        "intro": "Not every application is approved. This is Vikram, and his application is risky.",
        "amount": "He asks for ₹35,000 for medical costs, to be repaid in twenty-four months.",
        "cibil": "His CIBIL score is only 560, and he has worked for just one year.",
        "submit": "He submits the application, and the model checks the risk.",
        "rejected": "The application is rejected. The app also tried smaller amounts, but the risk was still too high.",
        "wait": "Vikram can apply again after thirty days. Until then, the form stays closed.",
    },
    "03_team_review": {
        "intro": "Some applications are decided by people, not by the model. Meera has a high income.",
        "amount": "She asks for ₹2,40,000 for her business, over thirty-six months.",
        "submit": "Her CIBIL score is 790. She submits the application.",
        "waiting": "With an income of ₹5,00,000 or more, the application goes to the team for review.",
        "team": "Now a team member logs in.",
        "details": "The team sees all the details in one place: income, CIBIL score, credit history, and past defaults.",
        "score": "The model's score is shown too, but only as a guide.",
        "limit": "The normal limit is ₹2,00,000. For a strong customer like Meera, the team may offer more.",
        "approve": "The team member enters the full amount, and approves.",
        "sure": "This can't be undone, so the app asks first.",
        "made": "The offer is made, and no application is waiting.",
        "customer": "Meera logs in again, and opens her loans.",
        "offer": "Her offer of ₹2,40,000 is there. She can accept it or decline it.",
    },
    "04_loan_repaid": {
        "intro": "When a loan ends, the team records what happened. A team member logs in.",
        "open": "The Running loans page shows every loan that is still open.",
        "result": "Asha has repaid her loan. The team member chooses Fully repaid, and the date.",
        "save": "The result is saved, after one more question.",
        "learn": "Real results like this one can later help to train a better model.",
        "customer": "Asha logs in, and looks at her loans.",
        "repaid": "Her loan is now shown as repaid. She is free to apply again.",
    },
    "05_admin": {
        "intro": "An admin manages the accounts of the team.",
        "create": "Here, the admin creates an account for a new team member, Kiran.",
        "created": "The account is created, and Kiran can log in.",
        "change": "If someone leaves the team, the admin can switch the account off.",
        "off": "It works at once. Kiran can no longer log in.",
        "history": "The History page shows who did what, and when.",
        "review": "Here are the repaid loan, and the review that the team approved.",
    },
    "06_forgotten_password": {
        "intro": "What if a customer forgets the password? Asha clicks Forgot password.",
        "email": "She enters her registered email, and asks for a code.",
        "code": "The code comes by email. She enters it here.",
        "new": "Then she chooses a new password, and types it again to confirm it.",
        "different": "The two do not match, so the app does not accept them.",
        "corrected": "She corrects the second one, and saves her new password.",
        "changed": "Her password is changed.",
        "log_in": "She logs in with the new one.",
        "done": "And she is back in her account.",
    },
    "07_on_a_phone": {
        "intro": "The Loan Portal also works on a phone.",
        "log_in": "Meera logs in, just like on a computer.",
        "offer": "She sees her offer, and can answer it right here.",
        "details": "Her details are easy to read, too.",
        "edit": "She can edit her home, her income, and her work. Her customer ID and date of birth stay locked.",
        "end": "That was the Loan Portal. Thank you for watching.",
    },
}

# How the voice says what is written differently.
SPOKEN = {
    "₹80,000": "eighty thousand rupees",
    "₹35,000": "thirty-five thousand rupees",
    "₹2,40,000": "two lahk forty thousand rupees",
    "₹2,00,000": "two lahk rupees",
    "₹5,00,000": "five lahk rupees",
    "CIBIL": "sibbil",
    "Asha": "Ahsha",
    "Vikram": "Vikrum",
    "Kiran": "Keeran",
    "11%": "eleven percent",
    "780": "seven eighty",
    "790": "seven ninety",
    "560": "five sixty",
    "customer ID": "customer eye dee",
}


def spoken(line: str) -> str:
    for written, said in SPOKEN.items():
        line = line.replace(written, said)
    return line
