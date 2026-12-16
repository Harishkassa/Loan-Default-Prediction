# Loan Default Prediction: Customer, Login and Loan Rules

Agreed with the user on 2026-12-16. **Where an older document disagrees, this one wins.** Only steps 1 to 6 (section 8) are built; the customer flow itself is not. **[Proposed]** marks a detail that was suggested and not separately confirmed. Points that still need an answer are in section 10.

## 1. Flow

1. A new customer registers; an old customer logs in. Both then use the same API and the same rules.
2. The customer applies: loan amount, purpose, tenure and CIBIL score, and confirms income and Employment_length.
3. The system loads the rest of the profile from the database. The customer ID comes from the login, never from the form.
4. The CIBIL score gives the rating; the rating gives the interest rate.
5. Past defaults give the loan limit. A larger request is cut to the limit.
6. The model scores the cut amount. The result is an offer, a rejection or manual review.
7. A full copy of the details used is saved with the application.
8. The customer has 7 days to accept an offer. An accepted loan is running until it is repaid or defaulted.

## 2. Where each detail comes from

| Profile | Every application | Worked out by the system |
|---|---|---|
| Email, password, phone | Loan_amount | Customer ID |
| Date of birth (entered once) | Loan_intent, tenure | Age (today's date and date of birth) |
| Home_ownership | CIBIL score, or "Mere paas CIBIL score nahi hai" | internal_credit_rating, Interest_rate |
| Employment_length | Employment_length, confirmed again | Loan_percent_income (offered amount / income, 2 decimals) |
| Income | Income, confirmed again | Credit_history_length (this year minus the year of the first loan or card) |
| Year of first loan or card, or "Kabhi nahi liya" | | Number of past defaults, and the model's `Default` |
| Defaulted before? Yes/No (new customers) | | Loan limit and offered amount |

Profile edits use PATCH. A customer cannot edit their ID, date of birth once entered, rating or default count.

## 3. Rules

### 3.1 Details needed to apply (new and old customers)

Nothing is filled in by us. Each row blocks the application until it is correct.

| Detail | Rule |
|---|---|
| Age | At least 21, worked out on the day of the application |
| Date of birth | Required. The form shows "Date of birth bharna zaroori hai". Saved only in `customer_profiles`; the application's copy keeps the age, not the date |
| CIBIL score | Required in every application. Choosing "Mere paas CIBIL score nahi hai" sends it to manual review |
| Income | Confirmed in every application |
| Tenure | Required. The customer picks 6, 12, 24 or 36 months |
| Employment_length | Required and confirmed in every application; 0 if not working; at most Age minus 15 |
| Year of first loan or card | Required. Choosing "Kabhi nahi liya" gives credit history 0 and manual review. A year in the future, or before the year of birth, is refused **[Proposed]** |

A first loan or card taken this year also gives credit history 0, so it goes to manual review too.

### 3.2 Rating and interest rate

The rating comes from the CIBIL score in the same application (without one, from the reviewer, see 3.6), and the interest rate from that rating. The old rating and rate in the CSV stay only in the old loan's record.

| CIBIL score | 800+ | 750+ | 700+ | 650+ | 600+ | 550+ | below 550 |
|---|---|---|---|---|---|---|---|
| Rating | A | B | C | D | E | F | G |
| Interest rate | 7.5% | 11% | 13.5% | 15.3% | 16.8% | 18.4% | 20.1% |

### 3.3 Past defaults and loan limit

| Past defaults | Largest new loan, as a share of yearly income |
|---|---|
| 0 | at most 25% |
| 1 | at most 15% |
| 2 | at most 10% |
| 3 or more | Reject, whatever the score |

- **One loan at a time:** a customer with a running loan cannot apply until it is fully paid. The form says so; it is not recorded as a rejection, so there is no 30-day wait **[Proposed]**.
- **Counting, CSV customers:** `Default` = Y counts as 1, and `Loan_status` = 1 counts as 1 more.
- **Counting, new customers:** a "Yes" at registration counts as 1.
- **Counting, everyone:** each default in our own system adds 1, and still counts after it is paid back. What the database says beats what the customer types.
- If the count is 1 or more, the model's `Default` is Y; otherwise N.
- **Unpaid default:** while a default in our own system is not paid back, no new loan. The old CSV loans count as finished and are not part of this rule.
- All of this also applies in manual review.

### 3.4 Offer or reject

1. If the request is above the limit, the amount is cut to the limit.
2. Loan_percent_income is worked out from that amount, and the model scores it.
3. A score below the bundle threshold (0.62) becomes an offer; 0.62 or more is a rejection.
4. The requested amount and the offered amount are both saved.

### 3.5 Tenure

- One instalment every month, so 12 months = 12 instalments. The first is due one month after the offer is accepted **[Proposed]**.
- The model does not use the tenure: a 6-month and a 36-month loan get the same score, even though longer loans may be riskier.
- It is saved with every application, so a later retraining could use it.

### 3.6 Manual review

- **When:** no CIBIL score, or credit history 0. Scores close to 0.62 are added only as a temporary step after drift (section 9). The team decides instead of the model; the limit in 3.3 still applies.
- **No CIBIL score and the team approves:** the reviewer chooses the rating, with E already selected, and the rate comes from the table in 3.2 (E = 16.8%).
- **Indicative score for the reviewer:** rating C (and its rate) if there is no CIBIL score, and a history of 2 years (the shortest in the training data) if it is 0. Rating C is used nowhere else. This score must not decide alone.

### 3.7 Status

| Status | Meaning | Next |
|---|---|---|
| manual review | waiting for the team | offered or rejected |
| offered | valid for 7 days | running (yes), declined (no) or expired (no answer) |
| rejected | may apply again after 30 days | end |
| declined, expired | may apply again at once | end |
| running | loan accepted | repaid or defaulted |
| repaid | fully paid | end |
| defaulted | an instalment is more than 90 days late | stays a default, even after it is paid back |

- One open application at a time: one in manual review or offered. A running loan also stops a new application (section 3.3).
- A phone number already registered cannot open a second account.

### 3.8 Who can do what

| Role | Can do |
|---|---|
| customer | see and edit their own profile, apply, answer an offer, see their own applications and results |
| team | `/predict`, `/predict_batch`, manual review, entering outcomes |
| admin | create team accounts |

## 4. Database (PostgreSQL 18 everywhere: local, Docker, cloud)

Three core tables, following the pattern of the reference project (`loan_default_risk_v3`):

| Table | Holds | Rule |
|---|---|---|
| `customer_profiles` | stable details | an edit adds a new row; old rows stay |
| `loan_applications` | one row per application, with a full copy of the details used, CIBIL score, tenure, requested amount, offered amount and status | the copy never changes; only the status moves on |
| `loan_outcomes` | the real result: repaid or defaulted, and whether a default was paid back later | entered by the team, never taken from a prediction |

Two supporting tables:

| Table | Holds | Why separate |
|---|---|---|
| `users` | email, phone, password hash, role (customer, team or admin), customer ID | login data stays away from loan data |
| `predictions` | score, decision, threshold, model version | predictions never mix with real outcomes |

Values are stored as received, not capped or filled in. The one exception is a wrong Employment_length in the old rows, which is stored as blank (section 5). No Feast, Redis, MongoDB or Airflow. Access is through SQLAlchemy.

## 5. Old dataset

- The 32,416 rows left after removing duplicates become customers `CUST_000001` to `CUST_032416`. New customers continue from `CUST_032417`.
- The IDs, emails and phones are made up, so they are for the demo only. The CSV has no IDs, dates or dates of birth; none are invented for dates.
- Login is created for about 10 demo customers **[Proposed]**.
- Their CSV loans count as finished, not running.
- **Blanks stay blank.** The median and KNN filling is used only for training data. The customer enters missing details when applying (section 3.1).
- **Date of birth and year of first loan or card:** the CSV has neither, so both are blank until the customer enters them.
- **Employment_length:** a wrong value (such as 123) is imported as blank.
- **Age, Credit_history_length, rating and Interest_rate:** kept only in the old loan's record, as in the CSV. None of them is used for a new application.
- **Past defaults:** by the counting in section 3.3, 21,767 customers start with 0, 8,479 with 1 and 2,170 with 2.
- The CSV file itself is never changed.
- Importing these rows does not change the training data or the model.

## 6. What was tested (6,484 test rows)

| Check | Result |
|---|---|
| Interest rate from the table instead of the real rate | 23 decisions change; cost Rs. 157,842 against Rs. 155,258 |
| `Default` switched from N to Y | 4 of 5,335 decisions change, so the model cannot be relied on for past defaults |
| Rating taken from a score built without the rating | right 33% of the time; cost Rs. 294,716, so not used |
| The 25% limit, in the training rows | 14% defaulted with a loan up to 25% of income, 53% above it; 19% of the rows are above it |
| Past defaulters in the training rows | 26% defaulted with a loan up to 15% of income, 37% between 15% and 20% |

**Not testable with this data:** the CIBIL bands, the difference between 1 and 2 past defaults, and people with no credit history, and a credit history of 1 year (the data starts at 2).

## 7. Limits

- CIBIL score and income are typed by the customer. That is fine for a demo; a real lender must verify both.
- Before any cloud deployment: demo logins off, HTTPS on, and compliance approval for storing phone numbers and applicant data.
- Forgot-password email is left out of the first version **[Proposed]**.

## 8. Build order

| Step | Work |
|---|---|
| 1 to 5 | Done: input checks, features, cleaning, encoding, bundle v1, `predictor.py` with its decision parity test |
| 6 | Done: the five database tables (`database/tables.py`, created by `scripts/create_database.py`) |
| 7 | Import the old rows, demo logins and phones |
| 8 | The rules in section 3: details, rating, limit, offer, status |
| 9 | Register, login, roles (customer, team, admin), profile edit |
| 10 | Apply API; `/health`; `/predict` and `/predict_batch` for the team only |
| 11 | Team review and entering outcomes |
| 12 | Simple web pages served by FastAPI **[Proposed]** |
| 13 | Docker |
| 14 | GitHub Actions and cloud |
| 15 | Hydra and DVC |
| 16 | MLflow and Evidently, with the monthly drift and approval-rate reports |
| 17 | Retraining by the rules in section 9 |

## 9. Retraining, drift and fairness

| Topic | Rule |
|---|---|
| Retraining | Every 90 days, on the old CSV plus approved loans that started at least 12 months ago. The first one is therefore possible about a year after launch |
| Label of a new loan | Ever more than 90 days late = 1, even if paid back later. Repaid, or still running and never more than 90 days late = 0. The 12 months apply to defaults too; taking them earlier would give the data too many defaults |
| Not used for training | Rejected applications |
| Minimum new data | At least 1,000 such new loans, 100 of them defaults; otherwise skip that round. These numbers are an estimate, not tested |
| Drift report | Every month, on all applications including rejected ones. If there is drift, look for the cause first; it never starts a retraining by itself |
| What drift is compared with | Interest_rate and Loan_percent_income: our own first 3 months of applications, because our rules change both; they are not judged before that. All other columns: the training data |
| If drift is found | Wrong data: fix the data. Customers really changed: the model stays as it is until the next retraining, and the rules are made stricter for a while, only after the project owner approves. For example, the 25% limit becomes 20%, and scores close to 0.62 go to manual review |
| Fairness check | With every retraining: equalized-odds gap between age groups at most 0.10, on the old test data and on approved loans that started at least 12 months ago |
| Fairness warning | Every month: approval rate by age group, as a warning only |
| Going live | A new model is a separate candidate. It goes live only if it is better than the current one and the project owner approves it |

The 6,484 old test rows, and the approved loans used for checking, must stay out of training; otherwise the checks prove nothing **[Proposed]**.

## 10. Still open

**Decisions kept open:** the Rs. 378 / Rs. 316 costs, the legal check, how long data is kept, the cloud provider, the CIBIL bands.

No rule clashes are open.

## 11. To change in the code later (not changed yet)

| Where | Change |
|---|---|
| `schemas.py` | Minimum age 18 becomes 21, with its tests |
| `schemas.py` | A new application form model in which the details in section 3.1 are required. `Applicant` still allows a blank Employment_length, Interest_rate and Loan_percent_income |
| New rules module | CIBIL to rating to rate, counting defaults, limit, offered amount, status |
| Loan_percent_income | The rules always calculate it from the offered amount, so `predictor.py` finds nothing to fill |
| Cleaner | No change. It stays in the bundle because the model was trained with it, but applications reach it with no blanks |
| `constants.py` | No change to the 18 to 60 range of `is_eligible`: the model was trained with it, and it is not the minimum age to apply |
