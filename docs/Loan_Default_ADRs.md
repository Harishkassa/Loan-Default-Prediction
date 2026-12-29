# Loan Default Prediction: Technology Choices and Architecture Decisions (ADRs)

> **Updated 2026-12-16:** login, a customer database, loan rules, team review and web pages are now in scope. `Loan_Default_Customer_Flow.md` describes them and wins where this document disagrees.

Each decision has the same short format: **Decision**, **Why**, **Alternatives considered**, **Trade-off**.
Status: **Decided** = you already chose it in the scope. **Approved** = my recommendation, approved by you on 2026-12-15. **Proposed** = my recommendation, waiting for your approval. **Open** = needs a fact or choice from you.
No benchmark was run; reasons are based on your project's size, scope and constraints, not on measured speed.

## Summary

| ADR | Area | Choice | Status |
|---|---|---|---|
| 01 | Code structure | Python package, notebooks kept as reference | Approved |
| 02 | API framework | FastAPI, model runs inside the API process | Approved |
| 03 | Input validation | Pydantic | Decided |
| 04 | Model files | Existing pickle files in a checked, versioned bundle | Approved |
| 05 | Packaging | Docker | Decided |
| 06 | Dependencies | `pyproject.toml` plus a fully pinned requirements file | Approved |
| 07 | Configuration | Hydra for training, environment variables for the API | Decided / Proposed |
| 08 | Data and pipeline versioning | DVC | Decided |
| 09 | Experiment tracking | MLflow | Decided |
| 10 | Drift monitoring | Evidently | Decided |
| 11 | CI | GitHub Actions | Decided |
| 12 | Testing | pytest | Approved |
| 13 | Cloud hosting | Managed container service (provider not chosen) | Open |
| 14 | Customer, application and outcome storage | PostgreSQL 18 through SQLAlchemy | Decided |
| 15 | Security in version 1 | Customer and team login | Decided (replaces "no authentication") |
| 16 | Model and tool versioning | One immutable bundle per model version | Approved |
| 17 | Past defaults and loan limits | Rules outside the model | Decided |

---

## ADR-01: Python package, notebooks as reference

- **Decision:** Move the logic into a Python package (`src/loan_default/`). Notebooks 01 to 08 stay unchanged.
- **Why:** The API, the training pipeline and the tests must run the same code, and notebooks cannot be imported cleanly or tested automatically.
- **Alternatives:** Run the notebooks in production (for example with Papermill): keeps the code as is, but is slow, hard to test and hard to call from an API. Copy the notebook code into the API file: quickest, but training and prediction would drift apart.
- **Trade-off:** Some one-time work to port the code; in return the parity tests can prove the package matches the notebooks.

## ADR-02: FastAPI, model inside the API process

- **Decision:** FastAPI with plain `def` routes; the model is loaded once at start-up and used in the same process.
- **Why:** Request and response models give automatic validation and an automatic `/docs` page. The model is small (the saved model file is about 560 KB) and prediction is quick CPU work, so a separate model server adds complexity without a clear gain. Your scope already lists three simple endpoints.
- **Alternatives:** Flask: simple and well known, but validation and API documentation need extra libraries. Django REST Framework: heavy for three endpoints. A model-serving framework (BentoML, Seldon, Triton-type servers): useful for many large models, more than this project needs. A queue with workers: only worthwhile for slow jobs.
- **Trade-off:** If traffic grows a lot, the model server can be split out later because the `Predictor` class (LLD section 4.7) is independent of FastAPI.

## ADR-03: Pydantic for input checking

- **Decision:** Pydantic models define each field's type, allowed values and range.
- **Why:** FastAPI uses it directly, so bad input becomes a clear 422 error naming the field before any model code runs. This is what protects the model from wrong categories and the divide-by-zero case.
- **Alternatives:** Hand-written `if` checks: easy to miss a case and hard to keep in step with the docs. marshmallow or Cerberus: similar jobs, but no built-in link to FastAPI.
- **Trade-off:** Allowed categories live in the schema and must be updated when a retrain adds a new category.

## ADR-04: Existing pickle files in a checked bundle

- **Decision:** Keep using your saved `final_model.pkl` and `preprocessor_for_encoding.pkl` (copied into bundle `v1`), plus a new saved cleaner. The bundle stores library versions and fingerprints, and loading is refused if parts or versions do not match.
- **Why:** It reuses the exact trained model, so no retraining is needed and the parity tests can check against your current results. Pickle is what your project already produces.
- **Alternatives:** XGBoost's own model format for the model only: safer and more portable, but the encoder and cleaner would still need another format. ONNX: fast and portable, but converting the encoder and cleaning steps is extra work and a new risk. `skops`: a safer way to save scikit-learn objects, but a new dependency and a re-save of existing files.
- **Trade-off:** Pickle files run code when loaded and depend on exact library versions. So they are loaded only from files built in our own pipeline, and the Docker image pins the versions (ADR-05, 06). The versions on your computer were not read yet; they must be read from the environment that made the pickles before pinning.

## ADR-05: Docker

- **Decision:** One Docker image holds the API, the bundle and pinned libraries, runs as a non-root user, and starts with one command. Base image: a slim Python image matching the pinned Python version **[Confirm]**.
- **Why:** Saved model files only load reliably with the same library versions; a container guarantees that on your laptop, in CI and in the cloud. It also makes rollback (redeploy the previous image) simple.
- **Alternatives:** Virtual environment on a server: fewer parts, but the environment can drift and is not repeatable. Conda environment: good for data science, heavier for deployment. Buildpacks (platform builds the image): less control over pinning. Serverless zip packages: tied to one provider and size limits.
- **Trade-off:** A bit more setup; the image must be rebuilt for each model or dependency change (which also gives a clean version tag).

## ADR-06: Pinned dependencies

- **Decision:** `pyproject.toml` for the package, and a fully pinned requirements file (exact versions, including `pandas<3`) generated from it and used by Docker and CI.
- **Why:** Your project currently has no dependency file and breaks on pandas 3.x.
- **Alternatives:** Poetry or uv with a lock file: also good, but a new tool for you to learn. Conda `environment.yml`: fine locally, heavier in containers. Unpinned `requirements.txt`: the problem we have today.
- **Trade-off:** Updating a library is a deliberate step followed by the parity tests.

## ADR-07: Hydra for training, environment variables for the API

- **Decision:** Hydra holds paths, seeds, costs, model parameters and thresholds for the pipeline (your scope). The running API reads only a few values (bundle folder, maximum batch size, log backend) from environment variables.
- **Why:** Hydra's command-line overrides suit experiments and DVC stages; containers are normally configured through environment variables.
- **Alternatives:** One `settings.py`: simplest, and used until Hydra is added. YAML plus argparse: works, but you would write the merging and override logic yourself.
- **Trade-off:** Two ways to configure; kept apart so each stays simple.

## ADR-08: DVC for data and pipeline

- **Decision:** DVC tracks data and model files and runs the pipeline stages (clean, split, features, encode, train, evaluate), including retraining of a separate candidate. Remote storage location **[Confirm]**.
- **Why:** Retraining must be repeatable and traceable to an exact data version; applicant data must stay out of Git.
- **Alternatives:** Git LFS: stores big files but has no pipeline or reproducibility. MLflow artifacts only: tracks outputs, but not data versions or the stage graph. Airflow: scheduling you excluded from scope, and heavier than needed.
- **Trade-off:** Needs a storage remote and a few new commands for the team.

## ADR-09: MLflow for experiment tracking

- **Decision:** MLflow logs parameters, metrics, thresholds, data version and model files for each training run; the current model's results are recorded as the baseline. Tracking only or registry too **[Confirm]**.
- **Why:** Right now results exist only as JSON files, which are hard to compare across runs.
- **Alternatives:** Weights & Biases: strong UI but a hosted service. DVC experiments: lighter, less rich comparison. Plain JSON files: what exists today.
- **Trade-off:** One more service or store to run.

## ADR-10: Evidently for drift monitoring

- **Decision:** Evidently compares a window of logged inputs with the training data and saves a report.
- **Why:** Ready-made drift reports for numeric and categorical columns; it needs only inputs, not outcomes. Notebook 08's own `StatisticalDriftDetection` class stays as a reference.
- **Alternatives:** Keep only your own class: already works, but you maintain statistics and reports yourself. NannyML, Alibi Detect, WhyLogs: comparable libraries; Evidently was in your scope.
- **Trade-off:** Another dependency whose report format can change between versions, so its version is pinned.

## ADR-11: GitHub Actions for CI

- **Decision:** On each push or pull request: install pinned dependencies, run tests, build the Docker image; deploy trigger **[Confirm]**.
- **Why:** Your repository is on GitHub, so CI sits next to the code with no extra system.
- **Alternatives:** Jenkins: flexible but needs a server to maintain. GitLab CI or CircleCI: fine, but tied to other hosting or extra accounts.
- **Trade-off:** Tied to GitHub; the workflow file is small and could be ported.

## ADR-12: pytest

- **Decision:** pytest, with FastAPI's test client for the endpoints. Tests include the parity tests against your notebook outputs (valid for bundle `v1`; see LLD section 10).
- **Why:** The standard Python test tool, with simple fixtures and readable failures.
- **Alternatives:** `unittest`: built in but more verbose. Notebook-based checks: not automatic.
- **Trade-off:** None significant.

## ADR-13: Cloud hosting (open)

- **Decision (proposed):** A managed container service that runs the Docker image, rather than virtual machines you manage. The provider is not chosen.
- **Why:** The service is small and stateless, so there is no need to manage servers; the platform provides health checks, restarts, HTTPS and basic metrics.
- **Alternatives:** A virtual machine running Docker: cheapest and simplest to understand, but you patch and monitor it yourself. Kubernetes: out of your scope and too heavy for one service. Serverless functions: possible, but a cold start has to reload the model and bundle checks.
- **Needs from you:** Provider, region, budget, and whether data may leave a specific country.

## ADR-14: PostgreSQL for customers, applications and outcomes

- **Decision (2026-12-16):** PostgreSQL 18 everywhere (local, Docker, cloud), through SQLAlchemy.
- **Why:** Customers, loans and outcomes must be joined by ID, which is a natural database join. One database in every environment avoids differences between local and cloud.
- **Alternatives:** SQLite locally: simpler, but behaves differently from the cloud database. MongoDB with Feast and Redis, as in the reference project: three systems for what one can do, and feature stores are out of scope.
- **Still open:** how long data is kept, and the cloud provider.

## ADR-15: Customer and team login

- **Decision (2026-12-16):** Customers register and log in with email and password; team members have their own role. This replaces the earlier "no authentication in version 1".
- **Why:** The service now shows personal loan history, so each customer must see only their own data.
- **Trade-off:** More to build (passwords, roles, web pages). Until it is built, the API runs only on the local computer.

## ADR-16: One immutable bundle per model version

- **Decision:** Model, cleaning tools, encoder, threshold and metadata are saved together in one folder with an ID and fingerprints. Old bundles are never edited; promotion and rollback switch the whole bundle; loading refuses a mismatched bundle (LLD section 7).
- **Why:** A model only gives correct scores with the cleaning tools and encoder it learned from; mixing versions fails silently.
- **Alternatives:** Separate files updated independently: easy to get out of step. A model registry for models only: does not cover the cleaning tools.
- **Trade-off:** A little more disk space per version.

## ADR-17: Past defaults and loan limits are rules outside the model

- **Decision (2026-12-16):** The number of past defaults sets the loan limit or a rejection, separately from the model's score.
- **Why:** The current model almost ignores past defaults: switching `Default` from N to Y changed 4 of 5,335 test decisions.
- **Alternatives:** Retrain with history features: not possible yet, because the dataset has no loan history per customer.
- **Trade-off:** The limits (15% and 10% of income) are business choices; the difference between 1 and 2 defaults cannot be checked with the current data.

---

## What I need from you

1. ~~Approve the Proposed choices (ADR-01, 02, 04, 06, 12, 16).~~ **Approved by you on 2026-12-15.** Still waiting: ADR-07 (the environment-variable part for the API).
2. Open items: cloud provider and region (ADR-13), how long data is kept (ADR-14).
3. The Python and library versions your pickles were made with, so ADR-05 and ADR-06 can pin the right ones.
