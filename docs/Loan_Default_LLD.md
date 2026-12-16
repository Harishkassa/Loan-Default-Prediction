# Loan Default Prediction: Low-Level Design (LLD)

> **Updated 2026-12-16:** login, a customer database, loan rules, team review and web pages are now in scope. `Loan_Default_Customer_Flow.md` describes them and wins where this document disagrees.

Draft v1. It turns the eight notebooks into a Python package plus a FastAPI service. This is a design on paper: no code was written and nothing in your project was changed.
It follows `Loan_Default_HLD.md` and `Loan_Default_Requirements.md` (v3). **[Confirm]** marks a choice that is yours.

---

## 1. Main idea

In the notebooks, each step lives in its own notebook and passes data to the next through CSV files. In the package, each step becomes a **module with functions or a small class**, and the same code is used by:

- the **training** stages (DVC, later),
- the **API** (live predictions),
- the **tests** (which prove the package gives the same answers as your notebooks).

One rule keeps training and prediction consistent: **a step is written once and imported by both.** Nothing is copied between training code and API code.

---

## 2. Notebook to module map

| Notebook step | New module | Becomes |
|---|---|---|
| 01 rename columns, tidy text | `data/ingest.py` | `load_raw`, `rename_columns`, `normalise_text` |
| 02 duplicates, 80/20 split | `data/split.py` | `drop_duplicates`, `split_train_test` |
| 02 blanks and data-entry errors | `cleaning.py` | `Cleaner` (fit on train, save, load, transform) |
| 04 and 05 new columns, rating map, Default flag, age group | `features.py` | `build_features` (pure function) |
| 05 70/30 split, one-hot encoder | `data/split.py`, `encoding.py` | `split_fit_validation`, `FeatureEncoder` |
| 06 training, grid search | `training/train.py` | `train_model` |
| 06 cost-based threshold | `training/threshold.py` | `find_cost_optimal_threshold`, `calculate_business_cost` |
| 06 metrics, test-once evaluation | `training/evaluate.py` | `evaluate` |
| 06 save model with metadata | `bundle.py` | `ModelBundle.save`, `ModelBundle.load` |
| (new) raw record to score | `predictor.py` | `Predictor.predict` |
| (new) retrain, compare, promote | `training/promote.py` | `compare_to_baseline`, `promote` |
| 08 drift | `monitoring/drift.py` | Evidently report function |
| (new) request log, outcomes | `logging_store.py`, `outcomes.py` | `RequestLog`, `build_matured_dataset` |
| (new) HTTP layer | `api/` | FastAPI app, routes, dependencies |
| 03 EDA, 07 fairness | stay as notebooks | not ported (fairness stays manual) |
| 05 WOE, credit score, high-risk flag | stay in notebook | the final model does not use them |

---

## 3. Package layout (proposed, not created)

```
project/
├── src/loan_default/
│   ├── constants.py        column names, categories, age bins, rating map
│   ├── schemas.py          Pydantic: request and response models
│   ├── errors.py           custom exceptions
│   ├── cleaning.py         Cleaner
│   ├── features.py         build_features
│   ├── encoding.py         FeatureEncoder
│   ├── bundle.py           ModelBundle (model + encoder + cleaner + threshold + metadata)
│   ├── predictor.py        Predictor: the one raw-to-decision chain
│   ├── logging_store.py    RequestLog
│   ├── outcomes.py         join logged requests with real outcomes
│   ├── data/               ingest.py, split.py
│   ├── training/           train.py, threshold.py, evaluate.py, promote.py
│   ├── monitoring/         drift.py
│   ├── stages/             one small script per DVC stage (later)
│   └── api/                main.py, routes.py, deps.py
├── conf/                   Hydra settings
├── tests/
├── artifacts/bundles/      new versioned bundles (existing files stay untouched)
└── multiple_stage_notebooks/   unchanged
```

---

## 4. Module responsibilities and interfaces

Signatures are sketches in Python style; exact names can change.

### 4.1 `constants.py`
Holds every fixed value in one place, copied exactly from the notebooks so nothing is retyped.

| Constant | Value |
|---|---|
| `INPUT_FIELDS` | Age, Income, Home_ownership, Employment_length, Loan_intent, internal_credit_rating, Loan_amount, Interest_rate, Loan_percent_income, Default, Credit_history_length (11) |
| `RATING_MAP` | A to G becomes 7 to 1 |
| `AGE_GROUP_BINS` / labels | 18-25, 26-35, 36-45, 46-60, 60+ |
| `MODEL_COLUMNS` | the 28 columns, in the model's order |
| `AGE_FIX`, `EMPLOYMENT_FIX` | 40 and 0 (the replacement values, now written down as constants and also stored in the saved Cleaner) |

### 4.2 `schemas.py` (Pydantic)

```python
class Applicant(BaseModel):
    Age: int                                  # 18 to 100 [Confirm range]
    Income: float                             # > 0
    Home_ownership: Literal["Rent","Mortgage","Own","Other"]
    Employment_length: float | None           # blank allowed
    Loan_intent: Literal[...6 values...]
    internal_credit_rating: Literal["A","B","C","D","E","F","G"]
    Loan_amount: float                        # > 0
    Interest_rate: float | None               # blank allowed
    Loan_percent_income: float | None         # supplied; calculated if blank
    Default: Literal["Y","N"]
    Credit_history_length: int                # > 0
    loan_reference: str | None                # for outcome matching, never a name or phone

class PredictResponse(BaseModel):
    score: float                              # 0 to 1, a risk ranking
    recommendation: Literal["approve","reject"]
    model_version: str
    threshold: float
    request_id: str

class BatchRequest(BaseModel):  applicants: list[Applicant]   # max size [Confirm]
class BatchResponse(BaseModel): results: list[PredictResponse]
class HealthResponse(BaseModel): status: str; model_version: str | None; loaded: bool
```

Field names match the renamed notebook columns. **[Confirm]** that callers use these names rather than the original dataset names (`person_age` and so on).

### 4.3 `cleaning.py`: `Cleaner`

Responsibility: everything notebook 02 does to fill blanks and fix entry errors, learned from training rows only, then reused unchanged.

```python
class Cleaner:
    def fit(self, train_df: pd.DataFrame) -> "Cleaner": ...
        # learns: age-group median table for Employment_length, overall median,
        #         KNN imputer + scaler for remaining blanks, replacement values
    def transform(self, df: pd.DataFrame) -> pd.DataFrame: ...
        # never learns anything; same output columns as input, no blanks
    def save(self, path: Path) -> None: ...
    @classmethod
    def load(cls, path: Path) -> "Cleaner": ...
```

Rules:
- `transform` on one row and on many rows gives the same answers.
- Uses the **same bins, neighbours (5) and order of steps as notebook 02**; the exact bins are copied from the notebook when coding.
- A value that cannot be filled raises `CleaningError` instead of passing a blank on.

### 4.4 `features.py`: `build_features`

```python
def build_features(clean_df: pd.DataFrame) -> pd.DataFrame:
    # adds is_eligible, age_employment_ratio, income_per_credit_year, age_group
    # maps internal_credit_rating A..G -> 7..1; converts Default Y/N -> True/False
    # returns the 14 model input columns (Age is used, then dropped)
```

- Pure function: no files, no state, same input gives same output.
- Raises `InvalidInputError` if Credit_history_length is 0 or less (the divide-by-zero case).

### 4.5 `encoding.py`: `FeatureEncoder`

```python
class FeatureEncoder:
    def fit(self, X_fit: pd.DataFrame) -> "FeatureEncoder": ...   # one-hot + passthrough
    def transform(self, X: pd.DataFrame) -> pd.DataFrame: ...     # 28 named columns
    def save(self, path) -> None: ...
    @classmethod
    def load(cls, path) -> "FeatureEncoder": ...
```

- Wraps your existing `preprocessor_for_encoding.pkl` (14 in, 28 out) and strips the prefixes `encoding_feature_pipeline__` and `numeric_passthrough__`, as the notebooks do.
- `transform` checks that the output columns equal `MODEL_COLUMNS`, in order, and raises `SchemaMismatchError` otherwise.
- Unknown categories are ignored by the encoder (existing behaviour), but Pydantic already blocks them at the door.

### 4.6 `bundle.py`: `ModelBundle`

Responsibility: keep everything needed to predict together, so they cannot go out of step.

```python
@dataclass(frozen=True)
class ModelBundle:
    model: XGBClassifier
    encoder: FeatureEncoder
    cleaner: Cleaner
    threshold: float          # read from metadata, not from code
    version: str
    metadata: dict            # parameters, metrics, library versions, trained_at, data version

    @classmethod
    def load(cls, folder: Path) -> "ModelBundle": ...   # raises ArtifactLoadError
    def save(self, folder: Path) -> None: ...
```

`load` also compares the saved library versions with the installed ones and refuses to start on a mismatch **[Confirm]** (or only warns).

**Bundle rule (see section 7):** the bundle's `metadata.json` stores a `bundle_id` and a fingerprint (hash) for `model.pkl`, `encoder.pkl` and `cleaner.pkl`. `load` checks that all three belong to the same bundle and raises `ArtifactLoadError` if not, so a model can never run with cleaning tools or an encoder from a different bundle.

### 4.7 `predictor.py`: the one chain

```python
class Predictor:
    def __init__(self, bundle: ModelBundle): ...
    def predict(self, applicants: list[dict]) -> list[Prediction]:
        # 1 DataFrame  2 cleaner.transform  3 build_features
        # 4 encoder.transform  5 model.predict_proba  6 score >= threshold -> reject

@dataclass
class Prediction:
    score: float
    recommendation: str       # "approve" or "reject"
    model_version: str
    threshold: float
```

- One applicant is a batch of one, so there is a single code path.
- Pure and stateless apart from the loaded bundle.
- Evaluation and the parity tests call this same class.

### 4.8 `logging_store.py`: `RequestLog`

```python
class RequestLog(Protocol):
    def write(self, request_id: str, raw: dict, result: Prediction, loan_reference: str | None) -> None: ...
```

- Logs the **raw inputs as received**, before cleaning, plus score, decision, model version, timestamp.
- Storage (database or object storage) is behind this interface **[Confirm]**; a local-file version is used in tests.
- Called after the response is ready; a failure is recorded and does not fail the prediction **[Confirm]**.

### 4.9 `outcomes.py`

```python
def add_outcomes(request_log_df, outcomes_df, window_days=120) -> pd.DataFrame:
    # joins by loan_reference; keeps only rows whose outcome is known
    # and older than the window; returns the matured training dataset
```

### 4.10 `training/`

| Module | Interface | Notes |
|---|---|---|
| `train.py` | `train_model(X_fit, y_fit, params) -> model` | XGBoost only by default **[Confirm]**; CatBoost and Random Forest stay in notebook 06 as the comparison |
| `threshold.py` | `find_cost_optimal_threshold(y, scores, fn_cost, fp_cost) -> float` | moved from notebook 06; costs come from config (378 and 316) |
| `evaluate.py` | `evaluate(model, X, y, threshold) -> dict` | ROC-AUC, PR-AUC, recall, precision, business cost |
| `promote.py` | `compare_to_baseline(candidate_metrics, baseline_metrics) -> bool`; `promote(candidate_dir)` | candidate is written to its own folder; promotion is an explicit call, never automatic |

### 4.11 `monitoring/drift.py`

```python
def run_drift_report(reference: pd.DataFrame, current: pd.DataFrame, out_path: Path) -> dict
```
Builds the Evidently report, saves it, and returns a short summary (drifted columns) that is also logged to MLflow.

### 4.12 `api/`

| File | Job |
|---|---|
| `main.py` | creates the app; on start-up loads the bundle once and keeps it |
| `routes.py` | `GET /health`, `POST /predict`, `POST /predict_batch` |
| `deps.py` | gives routes the `Predictor` and `RequestLog` |

Routes are thin: validate, call `Predictor.predict`, write the log, return. No data logic inside routes. Prediction is CPU work, so routes are plain `def` functions (FastAPI runs them in a thread pool).

---

## 5. Request path through the modules

```
POST /predict
   │ schemas.Applicant (Pydantic)           ── 422 with the bad field name
   ▼
api/routes.predict
   │
   ▼
predictor.Predictor.predict
   ├─ cleaning.Cleaner.transform            (saved tools)
   ├─ features.build_features               (shared code)
   ├─ encoding.FeatureEncoder.transform     (saved encoder, 28 columns checked)
   ├─ model.predict_proba                   (saved XGBoost)
   └─ score >= bundle.threshold ?  reject : approve
   │
   ├─► logging_store.RequestLog.write       (after the answer is ready)
   ▼
schemas.PredictResponse
```

## 6. Training path through the modules

```
data.ingest ─► data.split ─► Cleaner.fit/transform ─► build_features ─► split_fit_validation
   ─► FeatureEncoder.fit/transform ─► train_model ─► find_cost_optimal_threshold (validation)
   ─► evaluate (test, once) ─► ModelBundle.save (candidate folder) ─► compare_to_baseline ─► promote
```

Each arrow is a function call; later each stage becomes one DVC stage reading and writing files.

---

## 7. Artifacts and versions

Existing files in `artifacts/models/` stay exactly as they are. New bundles are written elsewhere:

```
artifacts/bundles/
├── v1/                      first bundle: your current model + encoder + newly saved cleaner
│   ├── model.pkl            copy of the current final_model.pkl
│   ├── encoder.pkl          copy of preprocessor_for_encoding.pkl
│   ├── cleaner.pkl          NEW (gap G1), fitted on the same training rows, no model retraining
│   └── metadata.json        threshold 0.62, parameters, metrics, library versions, data version
└── candidates/<run id>/     retrained models wait here until promoted
```

The API reads one bundle folder named in config (`serving.bundle_dir`). Rollback means pointing to the previous folder.

### The bundle rule

1. **Retraining refits everything that learns from data.** Each retraining runs `Cleaner.fit` (new medians, new KNN imputer) and `FeatureEncoder.fit` on the new training rows, then trains the model on the data they produce.
2. **All parts are saved together.** The new model, cleaning tools, encoder, threshold and metadata go into one new folder (a candidate bundle). Old bundles are never edited.
3. **Parts are never mixed.** A model is only used with the cleaning tools and encoder from its own bundle, because the model learned from data prepared by exactly those tools. Mixing (for example model v2 with cleaner v1) gives scores that are wrong without any error.
4. **Promotion and rollback switch the whole bundle.** Until a candidate is promoted, the API keeps using the current bundle, tools included.
5. **Loading enforces it.** `ModelBundle.load` checks the `bundle_id` and fingerprints of all parts and refuses to start if they do not match (section 4.6).

Example: bundle `v1` (current) and candidate `v2` (retrained after 4 months). The API uses `v1` model plus `v1` cleaner until `v2` is approved; after promotion it uses `v2` model plus `v2` cleaner.

---

## 8. Errors and how the API answers

| Error | Raised by | API answer |
|---|---|---|
| Bad field, wrong category or range | Pydantic, `InvalidInputError` | 422 naming the field (and the row for batches) |
| Cannot fill a blank | `CleaningError` | 422 |
| Column mismatch after encoding | `SchemaMismatchError` | 500, logged as a bug |
| Bundle missing or library mismatch | `ArtifactLoadError` | `/health` reports not loaded; predict answers 503 |
| Log store down | `RequestLog.write` | prediction still returned **[Confirm]**; failure counted |

The service never returns a guessed score.

---

## 9. Configuration (Hydra, later)

| Group | Keys |
|---|---|
| `data` | raw path, split sizes (0.2 and 0.3), seeds 42 and 32 |
| `cleaning` | neighbours 5, age fix 40, employment fix 0 |
| `model` | XGBoost parameters, models to train |
| `cost` | `fn_cost` 378, `fp_cost` 316 |
| `serving` | `bundle_dir`, max batch size, log backend |
| `promotion` | rule against the baseline (AUC 0.9411, cost Rs. 155,258) |

Until Hydra is added, these live in a plain `settings.py`; the interfaces above do not change.

---

## 10. Tests: how we know the package matches your notebooks

| Test | What it proves |
|---|---|
| `features` unit tests | each derived column, rating map, Default flag, zero-history error |
| `cleaning` unit tests | blanks filled from saved values, 144 becomes 40, 123 becomes 0, same result for one row or many |
| `encoding` unit test | 28 columns in the right order |
| **Parity: features** | features built from the raw test rows equal your saved `raw_X_holdout.csv` |
| **Parity: end to end** | `Predictor` on the raw test rows gives the same decisions as `fair_prediction.npy` and AUC 0.9411 |
| API tests | `/health`, `/predict`, `/predict_batch`, bad input, batch limit, log failure |
| Determinism | same input twice gives the same score |
| Bundle integrity | loading a bundle whose cleaner comes from another bundle fails with `ArtifactLoadError`; promotion and rollback switch all parts together |

The parity tests use your existing outputs as the correct answers, so any difference between the package and the notebooks shows up immediately. The raw test rows are recreated from the raw CSV with the same split and seed.

**When the 0.9411 match applies:** the parity tests (and the saved answers `fair_prediction.npy`, `raw_X_holdout.csv`, AUC 0.9411) are valid only for the current bundle `v1`, which has the same model, same cleaning tools and same test rows, so the result must match (AUC within a very small tolerance, decisions identical). They check that the *code* is correct. A retrained model (v2 and later) will have a different AUC, so it is **not** compared with 0.9411 for equality: it is checked by the release rule (`compare_to_baseline`, requirements NFR-14), and its own saved outputs become the parity reference for later code changes.

---

## 11. Build order inside Phase 1

Steps 1 to 4 are done. After step 5 the order in `Loan_Default_Customer_Flow.md` section 8 applies: the database replaces the separate request log, and the API comes after login and the loan rules.

1. `constants.py`, `schemas.py`, `errors.py`
2. `features.py` and its tests
3. `cleaning.py` (`Cleaner.fit` on the training rows) and its tests
4. `encoding.py`, `bundle.py` (build bundle `v1`, no retraining)
5. `predictor.py` and the two parity tests (**this proves Phase 1**)
6. `api/` and API tests
7. `logging_store.py`

Steps 1 to 5 close gaps G1 to G5 in `Gaps_Register_For_Build.md`.

---

## 12. Decisions (defaults adopted)

These are my suggested defaults. They are used in the design until you change them.

| # | Decision | Default adopted | Why |
|---|---|---|---|
| 1 | Caller field names | Renamed notebook names (Age, Income, Home_ownership, ...) | the model code already uses them |
| 2 | `Loan_percent_income` | Supplied value is used; if blank, calculated as Loan_amount / Income, rounded to 2 decimals (**approved 2026-12-16**) | always calculating differs from the training data in 1,010 of 32,581 raw rows and changes 1 test decision |
| 3 | Library version mismatch at start-up | Refuse to start (`/health` reports not loaded) | a silent wrong score is worse than no service |
| 4 | Models in the pipeline | XGBoost only; CatBoost and Random Forest stay in notebook 06 for comparison | simpler pipeline, same final model |
| 5 | Log store down | Prediction is still returned; the failure is counted and alerted | a log problem should not reject a customer |
| 6 | Batch rules | One bad row rejects the whole batch with the row number in the error; maximum 1,000 rows | simple, predictable behaviour |

Status: item 2 approved on 2026-12-16; the others are defaults, not yet approved by you.
