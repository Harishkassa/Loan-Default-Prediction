# Loan Default Prediction

A loan app: customers register, apply for a loan and get an offer; the team reviews special cases; an XGBoost model scores the risk of default. It has a web page, an API (FastAPI), a PostgreSQL database, and a pipeline that trains and compares new models.

The score ranks the risk; it is not an exact probability. The rules and the reasons for them are in [Loan_Default_Customer_Flow.md](docs/Loan_Default_Customer_Flow.md).

## Demo

A customer registers, applies, accepts the offer and receives the money (with voice and subtitles):

https://github.com/user-attachments/assets/8778600e-612e-4773-bafe-0455aabe6264

<details>
<summary>Six more short videos</summary>

**The model rejects a risky application**

https://github.com/user-attachments/assets/c4012427-3174-4b06-a926-83164011106e

**The team reviews a customer with a high income**

https://github.com/user-attachments/assets/46e5d896-75b1-4dea-af53-640c575a3a4d

**The team records that a loan is repaid**

https://github.com/user-attachments/assets/4e370cbc-becb-4c5b-a967-8d7408f2d867

**An admin manages accounts and sees the history**

https://github.com/user-attachments/assets/5e464bcf-606a-4533-aa43-b69f30d8a862

**A customer sets a new password**

https://github.com/user-attachments/assets/bc43423b-7a1b-4519-96c8-d079bcb36936

**The page on a phone**

https://github.com/user-attachments/assets/341bb687-5179-4bdf-a327-70a731d0db20

</details>

| | |
|---|---|
| **Apply for a loan**<br><img src="docs/images/apply.png" alt="Loan application form" width="400"> | **The offer**<br><img src="docs/images/offer.png" alt="Approved loan with the buttons to accept or decline" width="400"> |
| **The loan has started**<br><img src="docs/images/loan_running.png" alt="Running loan" width="400"> | **Rejected by the model**<br><img src="docs/images/rejected.png" alt="Rejected application with the day to apply again" width="400"> |
| **The team decides on special cases**<br><img src="docs/images/team_review.png" alt="Application in the team's review" width="400"> | **The team records how a loan ended**<br><img src="docs/images/record_result.png" alt="Form to record that a loan is repaid" width="400"> |
| **Who did what, and when**<br><img src="docs/images/history.png" alt="History page of the admin" width="400"> | **On a phone**<br><img src="docs/images/phone.png" alt="Loan offer on a phone" width="200"> |

The app and the model are real; the people are invented. The clock was moved to skip the two days until the money is ready, and the email codes were read from the app instead of a mailbox.

## Not in Git

| What | Where it goes |
|---|---|
| Passwords and settings | `.env`, made from `.env.example` |
| What the notebooks saved | `data/processed/`, `artifacts/` |
| Models trained later, reports, backups | `artifacts/bundles/v2` and up, `pipeline/`, `mlruns/`, `reports/`, `backups/` |

The public dataset (`data/raw/credit_risk_dataset.csv`) and the first model (`artifacts/bundles/v1`) are in Git, so the app runs right after a clone. Later models learn from real customers and must stay out. Tests that need something missing are skipped.

## Set up

Needs Git, Python 3.13, Docker Desktop and Windows (the commands are for PowerShell).

```powershell
git clone https://github.com/Harishkassa/Loan-Default-Prediction.git
cd Loan-Default-Prediction
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -c requirements.txt -e ".[api,database,queue,pipeline,dev]"
```

Make your own `.env` and fill in the blanks; [.env.example](.env.example) explains each setting:

```powershell
Copy-Item .env.example .env
```

Then make the other secrets, the tables and the first admin:

```powershell
docker compose up -d db
python scripts/create_database.py
python scripts/create_admin.py
```

## Run

```powershell
docker compose up -d --build
```

The page opens at http://127.0.0.1:8080. This also starts the email worker, Redis, a daily backup and email alerts. Stop it with `docker compose down`; never add `-v`, which deletes the database.

`--build` makes the app's image on your computer. To download the ready one from [Docker Hub](https://hub.docker.com/r/harish0511/loan-default) instead (every merge into `main` puts it there):

```powershell
docker pull harish0511/loan-default
docker tag harish0511/loan-default loan-default
docker compose up -d
```

The image has only the code. The clone is still needed: it brings `compose.yaml`, `configs/` and the model.

To work on the code, run the API without its container, at http://127.0.0.1:8000:

```powershell
docker compose up -d db redis
uvicorn --factory loan_default.api.main:create_app --host 127.0.0.1 --port 8000 --reload
```

`SHOW_DOCS=on` in `.env` then shows all routes at `/docs`.

## Test

```powershell
pytest
ruff check .
mypy
```

The database tests use their own empty schemas, never the real tables. GitHub runs the same checks on every push.

## Train a new model

| Command | What it does |
|---|---|
| `dvc repro` | Trains a candidate in `pipeline/` and compares it with the live model. Settings are in `configs/` |
| `python scripts/promote.py` | Makes the candidate live, only if it is better and you agree |
| `python scripts/promote.py --back-to v1` | Goes back to an earlier model |
| `docker compose restart api` | Needed after both, so the API loads the other model |
| `python scripts/monthly_report.py` | Drift and approval rates of last month, in `reports/monthly/` |
| `mlflow ui --backend-store-uri sqlite:///mlruns/mlflow.db` | All runs, at http://127.0.0.1:5000 |
| `python scripts/scheduled_jobs.py --install` | Lets Windows make the monthly report, and a candidate every 90 days. It never makes a model live |

## Folders

| Folder | What is in it |
|---|---|
| `src/loan_default/` | The app; see Design below |
| `scripts/` | Commands a person runs |
| `configs/` | Training settings, and `live_model.txt`: the model in use |
| `migrations/` | Changes to the tables ([README](migrations/README.md)) |
| `tests/` | The tests |
| `docs/` | Rules, design and decisions |
| `multiple_stage_notebooks/` | The notebooks the model came from; for reference only |

## Design

In `src/loan_default/`, from top to bottom:

```
web/  the page in the browser
  |
api/        routes, who may do what, the answers, try limits
  |
services/   the rules and steps: loans, reviews, accounts, logins, codes
  |
database/   tables and queries      ml/  the model      messaging/  Redis and email
```

- **A folder uses only the folders below it**, never one above. `api/` may read a list straight from `database/`, but every change goes through `services/`. `tests/test_package_structure.py` checks this.
- **Used by all:** `constants.py`, `settings.py`, `errors.py`, `schemas.py` (the forms people send) and `cleaning.py`. `cleaning.py` must stay where it is: the saved model `v1` remembers that place.
- **Beside the app:** `data/`, `training/`, `stages/` and `monitoring/` are for training and reports. The app never needs them.
- **Classes only for things that keep something** (the model bundle, the predictor, the codes, the try counters) or describe data (tables, forms). Everything else is a plain function.
