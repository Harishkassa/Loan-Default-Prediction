# Loan Default Prediction: Customer, Login and Loan Rules

Agreed with the user on 2026-12-16. **Where an older document disagrees, this one wins.** Steps 1 to 12 (section 8) are built. **[Proposed]** marks a detail that was suggested and not separately confirmed. Points that still need an answer are in section 10.

## 1. Flow

1. A new customer registers; an old customer logs in. Both then use the same API and the same rules.
2. The customer applies: loan amount, purpose, tenure and CIBIL score, and confirms income and Employment_length.
3. The system loads the rest of the profile from the database. The customer ID comes from the login, never from the form.
4. The CIBIL score gives the rating; the rating gives the interest rate.
5. Past defaults give the loan limit. A larger request is cut to the limit.
6. The model scores the cut amount. The result is an offer, a rejection or manual review.
7. A full copy of the details used is saved with the application.
8. The customer has 7 days to accept an offer. The money is ready 2 days (48 hours) later; until they receive it they can still cancel. Receiving it starts the loan, which is running until it is repaid or defaulted.

## 2. Where each detail comes from

| Profile | Every application | Worked out by the system |
|---|---|---|
| Email, password, phone | Loan_amount | Customer ID |
| Date of birth (entered once) | Loan_intent, tenure | Age (today's date and date of birth) |
| Home_ownership | CIBIL score, or "I don't have a CIBIL score" | internal_credit_rating, Interest_rate |
| Employment_length | Employment_length, confirmed again | Loan_percent_income (offered amount / income, 2 decimals) |
| Income | Income, confirmed again | Credit_history_length (this year minus the year of the first loan or card) |
| Year of first loan or card, or "I never had a loan or a credit card" | | Number of past defaults, and the model's `Default` |
| Defaulted before? Yes/No (new customers) | | Loan limit and offered amount |

Profile edits use PATCH. A customer cannot edit their ID, date of birth once entered, rating or default count.

## 3. Rules

### 3.1 Details needed to apply (new and old customers)

Nothing is filled in by us. Each row blocks the application until it is correct.

| Detail | Rule |
|---|---|
| Age | At least 21, worked out on the day of the application |
| Date of birth | Required. The form shows "Please enter your date of birth". Saved only in `customer_profiles`; the application's copy keeps the age, not the date |
| CIBIL score | Required in every application. Choosing "I don't have a CIBIL score" sends it to manual review |
| Income | Confirmed in every application |
| Tenure | Required. The customer picks 6, 12, 24 or 36 months |
| Employment_length | Required and confirmed in every application; 0 if not working; at most Age minus 15 |
| Year of first loan or card | Required. Choosing "I never had a loan or a credit card" gives credit history 0 and manual review. A year in the future, or before the year of birth, is refused **[Proposed]** |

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
- All of this also applies in manual review, with one exception: the 35% limit in 3.6.

### 3.4 Offer or reject

1. If the request is above the limit, the amount is cut to the limit.
2. Loan_percent_income is worked out from that amount, and the model scores it.
3. A score below the bundle threshold (0.62) becomes an offer.
4. At 0.62 or more, smaller amounts are tried: 20%, then 15%, then 10% of income, skipping any that is not below the amount already tried. The first one below 0.62 is offered; if none is, the application is rejected.
5. The requested amount and the offered amount are both saved.

### 3.5 Tenure

- One instalment every month, so 12 months = 12 instalments. The first is due one month after the loan start date **[Proposed]**.
- The model does not use the tenure: a 6-month and a 36-month loan get the same score, even though longer loans may be riskier.
- It is saved with every application, so a later retraining could use it.

### 3.6 Manual review

- **When:** no CIBIL score, credit history 0, or a yearly income of 5,00,000 or more (only 58 of the 32,581 dataset rows are that high, so the model's score is not reliable there; `REVIEW_FROM_INCOME` in `constants.py`). Scores close to 0.62 are added only as a temporary step after drift (section 9). The team decides instead of the model; the limit in 3.3 still applies.
- **Higher limit:** with a yearly income of 5,00,000 or more, a CIBIL score of 750 or more and 0 past defaults, the team may offer up to 35% of income. The team must enter the amount; if it does not, the offer is cut to 25% as usual. Never more than the customer asked for.
- **No CIBIL score and the team approves:** the reviewer chooses the rating, with E already selected, and the rate comes from the table in 3.2 (E = 16.8%).
- **Indicative score for the reviewer:** rating C (and its rate) if there is no CIBIL score, and a history of 2 years (the shortest in the training data) if it is 0. Rating C is used nowhere else. This score must not decide alone.

### 3.7 Status

| Status | Meaning | Next |
|---|---|---|
| manual review | waiting for the team | offered or rejected |
| offered | valid for 7 days | accepted (yes), declined (no) or expired (no answer) |
| accepted | the money is being prepared for 2 days, then waits 7 days for the customer | running (money received) or cancelled (by the customer, or not received in time) |
| rejected | may apply again after 30 days | end |
| declined, expired, cancelled | may apply again at once | end |
| running | money received; that day is the loan start date | repaid or defaulted |
| repaid | fully paid | end |
| defaulted | an instalment is more than 90 days late | stays a default, even after it is paid back |

- **No real money moves:** the 2 days are counted by the app itself (`MONEY_READY_AFTER_DAYS` in `constants.py`). No bank is connected and no bank account number is asked for.
- One open application at a time: one in manual review, offered or accepted. A running loan also stops a new application (section 3.3).
- **Double click, or two tabs or reviewers at once:** the first request counts. The second waits until it is saved and is then refused with the reason, for example "This offer was already accepted" (409). This holds for applying, accepting, declining, receiving, cancelling, team decisions and outcomes.
- A phone number already registered cannot open a second account.

### 3.8 Who can do what

| Role | Can do |
|---|---|
| customer | see and edit their own profile, apply, answer an offer, see their own applications and results |
| team | `/predict`, `/predict_batch`, manual review, entering outcomes |
| admin | everything the team can do, create team accounts, switch an account off or on, make a team member an admin or the other way round |

- **Login:** with the email or the customer ID, plus the password. The access token works for 15 minutes and is renewed by a refresh token in a cookie that scripts can't read. A login ends after an hour without use, after 12 hours, on log out (at once, on the server too), after a password reset, or if an old refresh token is used again (`auth/sessions.py`). On log out the cookie is deleted too, and the page says so if the server could not end the login.
- **Try limits:** after a limit the answer is 429 with the seconds to wait (`api/rate_limit.py`).

  | What | Limit |
  |---|---|
  | wrong passwords for one account, from any address | 5, then the account is locked for up to 15 minutes; a new password by email unlocks it |
  | login | 20 a minute from one address |
  | register, codes, new password | 5 a minute from one address |
  | renewing the access token | 60 a minute from one address |
  | `/predict`, `/predict_batch` | 60 and 10 a minute for one team member |

  A locked account also locks out its real owner for that time; that is the price of the lock. In Docker without a proxy all visitors have one address, so the limits per address are shared; the account lock is not. Behind a proxy, put its address in `TRUSTED_PROXY` in `.env`, and each visitor counts alone.
- **Switched-off accounts** are logged out at once, can't log in and get no code. Nothing is deleted. A customer can't become team or admin, and admins can't change themselves.
- **Passwords:** 8 to 128 characters, not a common one (a short built-in list, also with changes such as P@ssw0rd123), not only digits, and without the email name or phone number.
- **Forgot password:** a one-time code goes to the registered email and works once, for 5 minutes; a new one can be asked for after a minute. A reset ends all earlier logins. An unknown email gets the same answer, so nobody can find out who is registered (`password_reset.py`, `mail.py`).
- **Email check:** registering first sends a one-time code to the email (5 minutes, a new one after a minute). The account is created only after the code is entered; until then only the email and the code's hash are kept (`email_codes.py`). An email that already has an account is told so by email, not on the page. After registering, the customer logs in themselves.
- **Wrong email:** an admin can correct a customer's email, after making sure who is asking. The new address is not checked with a code.
- **Registering** needs age 21, the same as applying **[Proposed]**.
- **The first admin** is created on the computer with `scripts/create_admin.py`.
- **The team sees** the waiting reviews with the reason, the normal and largest amount, the rough score, and the customer's email and phone, so it can ask for papers such as a salary slip. It also sees running loans and unpaid defaults, with email and phone, so it can call about a late instalment.
- **On the web page** the login is kept only until the browser tab is closed. Every page has its name in the address (`#loans`), so back, forward and refresh work. The page types no rule number itself: it gets them from `GET /rules`, which reads `constants.py`.
- **Safety headers** are on every answer (`api/headers.py`). FastAPI's list of routes (`/docs`) is off; `SHOW_DOCS=on` in `.env` shows it when the API runs without Docker.
- **A decision or an outcome cannot be undone** through the API. The history says who made it: reviews, outcomes, email corrections, new team accounts, changed roles, switched-off accounts and password resets. Only an admin can read it.
- **Errors:** every error has the same form. If the database does not answer, or needs more than 5 seconds for one query (`QUERY_TIMEOUT` in `database/connection.py`; scripts have no such limit), the answer is 503 ("try again in a minute"). If two people save the same thing at the same moment, the second gets 409 ("please reload"). An unexpected error shows an error number that is also in the server log.
- **Redis** (in Docker, `compose.yaml`, only reachable from this computer) holds the try counts, the one-time codes (only as a hash; each disappears by itself after 5 minutes) and the emails waiting to be sent. It writes nothing to disk, because those emails contain codes: after a restart the customer asks for a new code. Logins stay in PostgreSQL. Without Redis the API counts the tries itself, but registering and forgot password answer 503 ("try again in a few minutes"); everything else works.
- **Emails** are sent by a Celery worker (`messaging/mail_queue.py`), which tries up to 4 times within about a minute. If no worker is running or Redis is down, the API sends the email itself, once. With a worker, the page says the code was sent before the mail server has accepted it; a final failure is only in the worker's log.
- **Long lists** (reviews, running loans, history) come in pages of 20.
- **Customers see** the status, amounts, rating, rate and dates, not the model's score.
- **`/predict` and `/predict_batch`** only calculate: nothing is saved and the loan limit is not applied.
- **The server does not start** if the model bundle is damaged or the library versions differ. `configs/live_model.txt` says which bundle is used.
- **Email and phone** cannot be edited yet: changing the phone would free the old number for a second account.

## 4. Database (PostgreSQL 18 everywhere: local, Docker, cloud)

Three core tables, following the pattern of the reference project (`loan_default_risk_v3`):

| Table | Holds | Rule |
|---|---|---|
| `customer_profiles` | stable details | an edit adds a new row; old rows stay |
| `loan_applications` | one row per application, with a full copy of the details used, CIBIL score, tenure, requested amount, offered amount and status | the copy never changes; only the status moves on |
| `loan_outcomes` | the real result: repaid or defaulted, and whether a default was paid back later | entered by the team, never taken from a prediction |

Supporting tables:

| Table | Holds | Why separate |
|---|---|---|
| `users` | email, phone, password hash, role (customer, team or admin), customer ID, switched on or off | login data stays away from loan data |
| `login_sessions` | who is logged in, with the refresh token as a hash | ended ones are deleted at the next login |
| `history` | who changed what, and when | rows are only added |
| `predictions` | score, decision, threshold, model version | predictions never mix with real outcomes |

Dates, each stored only for new loans because the CSV has none:

| Column | Meaning | Used for |
|---|---|---|
| `applied_at` | the customer applied | monthly drift report |
| `decided_at` | offered or rejected | 7-day offer, 30-day wait after a rejection |
| `accepted_at` | the customer accepted the offer | money ready after 2 days, cancelled 7 days after that |
| `loan_start_date` | the customer received the money | instalments, 12-month retraining rule |
| `outcome_date` | repaid or defaulted (in `loan_outcomes`) | when the loan ended |

The planned end is not stored: it is `loan_start_date` plus the tenure.

Values are stored as received, not capped or filled in. The one exception is a wrong Employment_length in the old rows, which is stored as blank (section 5). No Feast, MongoDB or Airflow. Access is through SQLAlchemy.

## 5. Old dataset

- The 32,416 rows left after removing duplicates become customers `CUST_000001` to `CUST_032416`. New customers continue from `CUST_032417`.
- The IDs, emails and phones are made up, so they are for the demo only. The CSV has no IDs, dates or dates of birth; none are invented for dates.
- Login is created for 10 demo customers: 4 with 0 past defaults, 3 with 1, 2 with 2, and 1 with blank job years.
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
| Trying smaller amounts (5,333 test customers without a past default, asking for 25% of income) | 156 more get an offer, 282 are still rejected. In the test and validation rows, 24 of 93 such customers with a loan that small really defaulted (26%), against 6% of those accepted at 25% |
| Loans of 25% to 35% of income, rating A or B, income 1,00,000 or more (all rows) | 1 of 34 defaulted; for incomes of 1,50,000 or more there is no such loan, so the 35% limit is not proven by the data |
| Past defaulters in the training rows | 26% defaulted with a loan up to 15% of income, 37% between 15% and 20% |

**Not testable with this data:** the CIBIL bands, the difference between 1 and 2 past defaults, and people with no credit history, and a credit history of 1 year (the data starts at 2).

## 7. Limits

- CIBIL score and income are typed by the customer. That is fine for a demo; a real lender must verify both.
- Before any cloud deployment: demo logins off, HTTPS on, `TRUSTED_PROXY` set to the cloud proxy, the secrets in the cloud's secret store, and compliance approval for storing phone numbers and applicant data.
- Registering and forgot password work only after a mail account is in `.env` (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`) (tried with a real Gmail account on 2026-12-17). The made-up demo emails can never receive a code.

## 8. Build order

| Step | Work |
|---|---|
| 1 to 5 | Done: input checks, features, cleaning, encoding, bundle v1, `ml/predictor.py` with its decision parity test |
| 6 | Done: the five database tables (`database/tables.py`, created by `scripts/create_database.py`) |
| 7 | Done: the old rows and 10 demo logins (`scripts/import_old_customers.py`) |
| 8 | Done: the rules in section 3 (`services/loan_rules.py` calculates, `services/loans.py` and `services/reviews.py` save each step; numbers in `constants.py`) |
| 9 | Done: register, login, roles and profile edit (`services/accounts.py`, `api/routes/accounts.py`) |
| 10 | Done: apply, see own applications, answer an offer (`api/routes/loans.py`); `/health`, and `/predict` and `/predict_batch` for the team (`api/routes/model.py`) |
| 11 | Done: team review and entering outcomes (`api/routes/team.py`) |
| 12 | Done: one web page at `/` for customers, the team and admins (`web/`, served by `api/pages.py`). Plain HTML and JavaScript, no new library |
| 13 | Done: Docker (`compose.yaml`) |
| 14 | Done: tests and an image build on GitHub (`.github/workflows/tests.yml`). Not done: cloud, not wanted for now |
| 15 | Done: Hydra settings (`configs/`) and the DVC pipeline (`dvc.yaml`, steps in `stages/`) |
| 16 | Done: MLflow (`training/tracking.py`, only on this computer) and the monthly report (`scripts/monthly_report.py`) |
| 17 | Done: retraining (`dvc repro`), going live and going back (`scripts/promote.py`) |
| 18 | Done: account lock and limits, accounts off and on, PostgreSQL in Docker, secrets, daily backups, alerts, and style, type and security checks on GitHub (section 12) |
| 19 | Done: clear database errors, a time limit for queries, safety headers, back and refresh on the page, rule numbers in one place, the live model as a setting, scheduled jobs, and tests with a small made-up model on GitHub |

## 9. Retraining, drift and fairness

| Topic | Rule |
|---|---|
| Retraining | Every 90 days, on the old CSV plus approved loans that started at least 12 months ago. The first one is therefore possible about a year after launch |
| Label of a new loan | Ever more than 90 days late = 1, even if paid back later. Repaid, or still running and never more than 90 days late = 0. The 12 months apply to defaults too; taking them earlier would give the data too many defaults |
| Not used for training | Rejected applications |
| Minimum new data | At least 1,000 such new loans, 100 of them defaults; otherwise skip that round. These numbers are an estimate, not tested |
| Drift report | Every month, on all applications including rejected ones. If there is drift, look for the cause first; it never starts a retraining by itself |
| What drift is compared with | Interest_rate and Loan_percent_income: our own first 3 months of applications, because our rules change both. If those hold fewer than 300 applications, the period grows by a month at a time until it has 300; the report says "Not judged yet" until then. All other columns: the training data |
| When a column has drifted | Both must be true: the p-value is below the limit (0.05 divided by the number of columns), so the change is not chance, **and** the PSI is 0.2 or more, so the change is big (`PSI_LIMIT` in `monitoring/drift.py`). The PSI compares the shares of rows in boxes: for numbers 10 quantile boxes made from the training data (for Interest_rate and Loan_percent_income from our own first months), for categories one box per category. The report shows the PSI of every column |
| How many applications a month needs | 300 (`MIN_APPLICATIONS` in `monitoring/monthly.py`); with fewer, neither drift nor approval rates are judged. The same 300 applies to our own first months, which Interest_rate and Loan_percent_income are compared with. Measured with random months from the 6,484 test rows, so without a real change: some column reached a PSI of 0.2 in 28% of the months with 100 applications, 2.3% with 150, and 0% with 200 and 300. **300 is a deliberate choice:** 200 would already be enough, but for a real lender 300 applications a month are few, so the safer number costs nothing. Income passes 0.2 when it changes by about 25 to 30% |
| If drift is found | Wrong data: fix the data. Customers really changed: the model stays as it is until the next retraining, and the rules are made stricter for a while, only after the project owner approves. For example, the 25% limit becomes 20%, and scores close to 0.62 go to manual review |
| Fairness check | With every retraining: equalized-odds gap between age groups at most 0.10, on the old test data and on approved loans that started at least 12 months ago |
| Fairness warning | Every month: approval rate by age group, as a warning only |
| Going live | A new model is a separate candidate. It goes live only if it is better than the current one and the project owner approves it |

The 6,484 old test rows, and the approved loans used for checking, must stay out of training; otherwise the checks prove nothing. Built so: the newest 20% of the new loans only check **[Proposed]**.

**By itself:** Windows starts `scripts/scheduled_jobs.py` every day at 11:00, or as soon as the computer is on. It makes the report of last month if it is missing, and runs `dvc repro` if the last time was 90 or more days ago. The result comes by email to `ALERT_EMAIL`; the log is `reports/scheduled_jobs.log`. Docker must be running, otherwise it is tried again the next day. **It never makes a model live.** `--install` sets the task up on a computer, `--remove` stops it.

**How to do it by hand** (activate `.venv` first)

| When | Command | What happens |
|---|---|---|
| Every 90 days | `dvc repro` | Takes finished loans from the database. Too few: the round is skipped. Enough: trains a candidate in `pipeline/` and compares it with the live model |
| If the candidate is better | `python scripts/promote.py` | Asks for approval, saves it as the next version (`v2`) and makes it live after a restart: `docker compose restart api`. No new image is needed |
| If it disappoints | `python scripts/promote.py --back-to v1` | Goes back to the old one |
| Every month | `python scripts/monthly_report.py` | `reports/monthly/<month>/report.html` with two separate checks, each with its own warnings: 1. drift, 2. approval rates by age group. The charts of the drift check are in `drift.html` |
| To see all runs | `mlflow ui --backend-store-uri sqlite:///mlruns/mlflow.db` | Opens at http://127.0.0.1:5000 |

"Better" means: lower cost on every check, AUC not lower on any, age-group gap at most 0.10. A month needs 300 applications to be judged (measured, see the table above). Estimates, not tested: an age group needs 30 people; a group approved less than 80% as often as the best group gives a warning.

## 10. Still open

**Decisions kept open:** the Rs. 378 / Rs. 316 costs, the legal check, how long data is kept, the cloud provider, the CIBIL bands.

No rule clashes are open.

## 11. Notes on the code

The folders, and which may use which: [README](../README.md), Design.

| Where | Note |
|---|---|
| `schemas.py` | Minimum age is 21. `LoanForm` is the customer's form. `Applicant`, for the team's `/predict`, still allows a blank Employment_length, Interest_rate and Loan_percent_income |
| `ml/predictor.py` | The rules always calculate Loan_percent_income from the cut amount, so it finds nothing to fill |
| Cleaner | It stays in the bundle because the model was trained with it, but applications reach it with no blanks |
| `constants.py` | The 18 to 60 range of `is_eligible` stays: the model was trained with it, and it is not the minimum age to apply |
| Outcomes | A default can be entered only from the day it is possible: more than 90 days after the first instalment |

## 12. Running it safely

`docker compose up -d --build` starts everything (`compose.yaml`):

| Container | Work |
|---|---|
| `api` | the API and the web page, http://127.0.0.1:8080 |
| `worker` | sends the emails |
| `db` | PostgreSQL 18, on this computer at port 5435; its data is in the Docker volume `loan-default_postgres_data` |
| `redis` | try counts, codes, waiting emails |
| `backup` | one backup a day |
| `watch` | sends an email when something breaks |

- **Database:** moved on 2026-12-22 from the PostgreSQL installed on Windows (port 5433), and every row was compared. The old one was not changed, so it is a copy from that day. `docker compose down -v` would delete the new one; without `-v` nothing is lost.
- **Backups** (`docker/backup.sh`) go to `BACKUP_DIR` in `.env`: the database every day, and the models, MLflow runs and raw data when they have changed. Nothing is deleted, about 1 MB a day. This takes the place of a DVC remote. They contain applicant data, so the folder must stay private. **A backup on the same disk is lost with the disk: set `BACKUP_DIR` to another disk.**
- **Reading a backup back:** `python scripts/restore_backup.py <file>` makes a new database next to the live one and prints the number of rows. To use it, put its name in `DB_NAME`.
- **Alerts** (`monitoring/watch.py`) go to `ALERT_EMAIL`, or to `SMTP_USER` if that is blank: the API, the database, Redis or the email worker does not answer for 3 minutes, no database backup for 2 days, or an unexpected error (one email per 15 minutes). A second email says that it works again. If the computer or Docker is off, nobody is told.
- **Logs** stay on disk, up to 50 MB per container: `docker compose logs api`.
- **Secrets** are in `.env`, which only this computer has. Each container gets only the ones it needs, as files in `/run/secrets`. New ones once a year, or at once if someone may have seen them: `python scripts/change_secrets.py AUTH_SECRET REDIS_PASSWORD DB_PASSWORD`. The mail password is changed at the mail provider.
- **Checks:** `ruff check src scripts tests migrations`, `mypy` and `pip-audit` run on GitHub with every push. On 2026-12-22 `orjson` and `pillow` had known holes without a fixed version; they are listed as exceptions in `tests.yml`. Only DVC and matplotlib use them, not the API.
