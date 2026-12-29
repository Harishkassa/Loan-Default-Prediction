# CLAUDE.md: Loan Default Prediction (project memory)

This file is the memory handed over from a long planning chat. Read it first, then `docs/`. Updated 2026-12-16.

## 1. How to work with me (the user)

- I prefer very short answers. When I write Hinglish, reply in Hinglish; when I write English, reply in English.
- Do what I ask, nothing extra. Ask before anything destructive. No commit or push unless I ask.
- Say clearly what you could not verify.

## 2. Project and location

- Credit-risk binary classifier: predict loan default (`Loan_status` = 1 means default).
- Working folder: `C:\projects\loan-default` (git repo; work on branch `dev`, and a pull request brings it to `main`; remote `origin` = https://github.com/Harishkassa/Loan-Default-Prediction.git).
- The original copy at `C:\Users\dell\OneDrive\Pictures\Documents\multiple_models_works - Copy - Copy\project` is a backup. Do not edit it.
- Python 3.13, virtual environment `.venv` in the project root, packages pinned in `requirements.txt` (extras in `pyproject.toml`).
- Key pins: **scikit-learn 1.7.0** and **xgboost 3.2.0** (the versions that created the saved model files; do not change without retraining), **pandas < 3** (notebook 05 breaks on pandas 3).

## 3. Hard rules

1. Do **not** modify notebooks 01 to 08 (`multiple_stage_notebooks\`), `data\raw\`, or anything in `artifacts\`.
2. Never overwrite `artifacts\models\final_model.pkl`. Retraining writes a separate candidate; promotion is an explicit step.
3. Do not retrain the current model unless I ask.
4. Archive instead of deleting. Never force-push.
5. Do not start DVC, MLflow, Hydra, Docker, CI or cloud deployment until I say go. Build only the phase I name.
6. `data\`, `artifacts\`, `reports\` are git-ignored on purpose. Only the public dataset `data\raw\credit_risk_dataset.csv` and bundle `v1` are in Git (my decision, 2026-12-29); real customers' data and later models never go in.

## 4. The current model (live files)

- XGBoost (100 trees, depth 8, learning rate 0.1, reg_lambda 1, scale_pos_weight 2), decision threshold **0.62** (reject if score >= 0.62).
- Held-out test (6,484 rows, scored once): ROC-AUC **0.9411**, PR-AUC 0.8984, recall 0.7257, precision 0.9754, 389 missed defaulters, 26 wrongly rejected, business cost **Rs. 155,258** (assumed costs: Rs. 378 missed defaulter, Rs. 316 wrongly rejected applicant; to be confirmed by the business).
- Fairness (age groups): equalized-odds gap 0.0453 (limit 0.10), no correction applied. Drift (train vs test): 0 of 12 columns drifted.
- The score is a risk ranking, not a calibrated probability.
- Other models (not used): CatBoost, Random Forest.
- Older numbers (threshold 0.63, AUC 0.9435) in earlier documents are out of date.

## 5. Data and flow (details in `docs/Loan_Default_Data_Flow.md`)

- Raw data `data\raw\credit_risk_dataset.csv`: 32,581 rows, 12 columns, 21.8% defaults; 165 duplicates; 895 blank Employment_length, 3,116 blank Interest_rate.
- Steps: rename, dedupe (32,416), 80/20 split (seed 42: 25,932 train, 6,484 test), clean (group median + KNN imputer, Age >= 100 becomes 40, Employment_length >= 100 becomes 0; fit on train only), build features, 70/30 split of train (seed 32: 18,152 fit, 7,780 validation), one-hot encode, train, pick threshold on validation by minimum business cost, test once.
- API input: 11 fields (Age, Income, Home_ownership, Employment_length, Loan_intent, internal_credit_rating, Loan_amount, Interest_rate, Loan_percent_income, Default, Credit_history_length) using the renamed notebook names.
- Model input: 14 columns after features, 28 columns after `preprocessor_for_encoding.pkl`.

## 6. Scope

In scope: reuse the XGBoost model and preprocessing; API (`/health`, `/predict`, `/predict_batch`); Pydantic validation; tests; Hydra config; DVC pipeline (retraining as a separate candidate); MLflow; Evidently drift; Docker; GitHub Actions; cloud deploy; request logging and real outcomes for retraining (every 90 days, if there is enough new data). Added on 2026-12-16: customer database, register and login, loan rules, team manual review, simple web pages, fairness check with every retraining and a monthly approval-rate warning by age group (see `docs/Loan_Default_Customer_Flow.md`).
Out of scope for now: per-prediction explanations, Kubernetes, Airflow, feature stores.

## 7. Design decisions already made

- Package in `src\loan_default\`; notebooks stay as reference. FastAPI with the model loaded once in the same process. Pydantic. Docker. pyproject plus pinned requirements. pytest. DVC, MLflow, Evidently, GitHub Actions, Hydra. Approved ADRs: 01, 02, 04, 06, 12, 16 (see `docs/Loan_Default_ADRs.md`).
- **Bundle rule:** each retraining refits the cleaning tools and the encoder too, and saves them with the new model in one bundle. A model is only used with the tools from its own bundle. Promotion and rollback switch the whole bundle; loading refuses mismatched parts.
- Drift reports use only logged inputs (no outcomes needed). Real outcomes of approved loans that started at least 12 months ago are used for performance checks and retraining; rejected applications are not. Nothing is promoted automatically. Since 2026-12-22 (approved) a Windows task makes the monthly report and trains a candidate every 90 days; going live stays my decision.
- Default answers for the LLD section 12 questions (not yet approved by me): renamed field names; `Loan_percent_income` used as supplied, calculated as Loan_amount / Income (2 decimals) only if blank (**approved 2026-12-16**); refuse to start on a library version mismatch; XGBoost only in the pipeline; reply even if the log store is down; reject the whole batch on one bad row, maximum 1,000 rows.

- **Customer flow (approved 2026-12-16, details in `docs/Loan_Default_Customer_Flow.md`, which wins over older documents):** PostgreSQL 18 everywhere; three core tables (`customer_profiles`, `loan_applications`, `loan_outcomes`) plus `users` and `predictions`; CIBIL score gives the rating, the rating gives the interest rate; minimum age 21; one loan at a time (the running one must be repaid first); after accepting, the money is ready 2 days later and the loan starts only when the customer receives it (they can cancel until then); a loan is limited to 25% of income with 0 past defaults, 15% with 1, 10% with 2, and 3 or more means no loan (the team may go up to 35% if income is 5,00,000+, CIBIL 750+ and 0 past defaults); no CIBIL score, credit history 0 or a yearly income of 5,00,000 or more goes to manual review; roles customer, team and admin.

## 8. Current state

Done: audit and fixes of the notebooks; model and pickles verified; environment files; design documents; **Steps 1 to 12**: `constants.py`, `schemas.py`, `errors.py`, `ml/features.py`, `data/ingest.py`, `data/split.py`, `cleaning.py`, `ml/encoding.py`, `ml/bundle.py`, `ml/predictor.py`, and bundle `v1` in `artifacts\bundles\v1` (built by `scripts\build_bundle_v1.py`); the PostgreSQL tables in `database\tables.py`, created (empty) in database `loan_default` in Docker (port 5435, moved there on 2026-12-22; the one on Windows, port 5433, is an old copy) by `scripts\create_database.py`, with the login in `.env` (git-ignored). Table changes go through Alembic (`migrations\README.md`). The 32,416 old customers and 10 demo logins are imported (`scripts\import_old_customers.py`; demo password is `DEMO_PASSWORD` in `.env`). All of it is committed and pushed. The folders of `src\loan_default\` since 2026-12-22: `api\` (routes) uses `services\` (rules and steps), which uses `database\`, `ml\` and `messaging\`; never the other way (`tests\test_package_structure.py` checks it; README, Design). `cleaning.py` must stay in the root: `v1`'s pickle remembers its place. The loan rules are in `services\loan_rules.py`, the steps in `services\loans.py` (customer) and `services\reviews.py` (team), the queries in `database\applications.py`; register, login and profile edit are in `services\accounts.py`; the forms are in `schemas.py`, the answers in `api\responses.py`, the routes in `api\routes\`; error answers in `api\errors.py`, the request log in `api\request_log.py`, logins in `services\logins.py`, who changed what in `database\history.py`; the try limit, the one-time codes and the email queue use Redis (`compose.yaml`, port 6380, `docker compose up -d db redis`) and a Celery worker (`messaging\mail_queue.py`, start it in a second terminal: `celery -A loan_default.messaging.mail_queue worker -l info`), and without Redis the API works except registering and forgot password (their codes are only in Redis, 5 minutes); the web page is in `web\`, opens at `/` and gets the rule numbers from `GET /rules`; `/docs` is off unless `SHOW_DOCS=on`. Registering (a code confirms the email, `services\email_codes.py`) and forgot password need the `SMTP_...` settings in `.env` (set; a real code arrived on 2026-12-17). After changing `.env`, open a new VS Code terminal: the old one keeps the old values, and they win over the file. Start the API: `uvicorn --factory loan_default.api.main:create_app --host 127.0.0.1 --port 8000`.
Docker: `docker compose up -d --build` starts the API (http://127.0.0.1:8080), the email worker, PostgreSQL, Redis, daily backups (`docker\backup.sh`, to `BACKUP_DIR`) and alerts by email (`monitoring\watch.py`); the model is mounted and the passwords come as Docker secrets from `.env`, never in the image. Details: `docs\Loan_Default_Customer_Flow.md` section 12. CI: `.github\workflows\tests.yml` runs ruff, mypy, pip-audit and the tests on every push, and only on `main` builds the image and pushes it to Docker Hub (secrets `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` on GitHub); the tests that need the real data or model are skipped there, and others use a small made-up model (`made_up_bundles` in `tests\conftest.py`).
Training: `dvc repro` runs the steps in `stages\` (`dvc.yaml`, settings in `configs\` with Hydra) and writes a candidate to `pipeline\`, compared with the live bundle; `scripts\promote.py` makes it live or goes back (it changes `configs\live_model.txt`; then only `docker compose restart api`); `scripts\monthly_report.py` makes the Evidently drift page and the approval rates; `scripts\scheduled_jobs.py` does both when due (daily Windows task "Loan default scheduled jobs", 11:00, log in `reports\scheduled_jobs.log`); MLflow keeps the runs in `mlruns\` (both folders are git-ignored). Trained again on the same data, the candidate is slightly worse than `v1` (cost 158,368 against 155,258, threshold 0.56): 15 filled interest rates differ with the library versions. So `v1` stays live. Evidently needs plotly 5; the notebooks were not run with it. Not done: cloud.

## 9. What to build next (only when I say go, one step at a time)

The full order is in `docs/Loan_Default_Customer_Flow.md` section 8. Step 5 is done: `Predictor` decisions equal `artifacts\predictions\fair_prediction.npy` (parity test, valid for bundle `v1` only). Steps 6 to 11, the database tables, the old-row import, the loan rules, the login, the apply API, the team review with outcomes and the web page, are done. Steps 13 to 17 (Docker, CI, Hydra, DVC, MLflow, Evidently, retraining) are done; cloud deployment is not wanted for now.

Copy the exact age bins, KNN settings and step order from notebook 02; do not guess them.

## 10. Open decisions (mine to make)

Cloud provider and region; how long applicant data is kept; the CIBIL bands (a guess, not testable with our data); compliance review of age-based features (`age_group`, `is_eligible`, `age_employment_ratio`) and of storing applicant data; approval of the Rs. 378 / Rs. 316 costs.

## 11. Known uncertainties

- Library versions on my machine were never read directly; pins come from the saved pickles. CatBoost recompute gave AUC 0.9307 against 0.9301 in its metadata (cause unknown; not the final model).
- Grid search seeding not verified. No latency or load figure was measured; 200 ms and 99.5% availability are only proposals.
- No lending or data-protection rule was checked. `git status` and the remote state were not checked.
- Housekeeping: stray file `sdd` in the root (saved `git diff` output); wrong catboost path in `.gitignore`; one-line README; stale artifacts (`artifacts\models\metadata.json`, `fairness_optimizer_NOT_ADOPTED.pkl`, `artifacts\features\X_train.json`, `train_cat_features.json`).

## 12. Documents in `docs\`

| File | What it is |
|---|---|
| `Loan_Default_Customer_Flow.md` | customers, login, database, loan rules and build order (newest, wins over the others) |
| `Loan_Default_Requirements.md` | functional and non-functional requirements (v3) |
| `Loan_Default_HLD.md` | overall architecture |
| `Loan_Default_LLD.md` | modules, interfaces, tests, build order |
| `Loan_Default_ADRs.md` | technology choices and reasons |
| `Loan_Default_Data_Flow.md` | training and inference data flow |
| `Gaps_Register_For_Build.md` | every open gap and decision |
| `Loan_Default_Project_Documentation.md` | dataset, preprocessing, artifacts, notebook workflow (live numbers) |
| `Reusable_Components_and_Deployment_Gaps.md` | reusable code and deployment gaps |

These were drafted outside the project and are drafts until I approve them.
