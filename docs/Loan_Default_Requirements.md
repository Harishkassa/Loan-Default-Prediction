# Loan Default Prediction: Functional and Non-Functional Requirements (v3)

> **Updated 2026-12-16:** login, a customer database, loan rules, team review and web pages are now in scope. `Loan_Default_Customer_Flow.md` describes them and wins where this document disagrees.

Status: draft for your review. Updated with your agreed scope and the retraining data requirement (request logging and outcome collection). No code or project file was changed.
Basis: the live project (XGBoost model, threshold 0.62, 11 applicant inputs, notebooks 01 to 08).
Items marked **[Confirm]** are my proposals or decisions that are yours to make; nothing marked that way has been measured.

## 1. Purpose and scope

A service that takes loan applicant details and returns a default risk score plus an approve/reject recommendation, built on the existing XGBoost model and preprocessing, with a reproducible pipeline around it.

**In scope**

| Area | What is included |
|---|---|
| Model | Reuse the existing XGBoost model and its preprocessing (no change to the current model) |
| API | `/health`, `/predict`, `/predict_batch` |
| Input checking | Pydantic validation |
| Quality | Automated tests |
| Config | Hydra |
| Pipeline | DVC pipeline, including retraining as a separate candidate model |
| Tracking | MLflow |
| Monitoring | Evidently drift monitoring |
| Retraining data | Logging of every API request and collection of the actual loan outcome after about 4 months |
| Delivery | Docker, GitHub Actions CI, cloud deploy |

**Out of scope for now**

Per-prediction explanations, automated fairness monitoring (fairness stays in notebook 07), Kubernetes, Airflow, feature stores.

## 2. Functional requirements (how the system works)

### 2.1 Prediction API

| ID | Requirement |
|---|---|
| FR-1 | `POST /predict` accepts one applicant with these 11 fields: Age, Income, Home_ownership (Rent / Mortgage / Own / Other), Employment_length, Loan_intent (6 values), internal_credit_rating (A to G), Loan_amount, Interest_rate, Loan_percent_income, Default (Y/N, earlier default on file), Credit_history_length. |
| FR-2 | `POST /predict_batch` accepts a list of applicants and returns one result per applicant, in the same order. **[Confirm]** maximum batch size. |
| FR-3 | `GET /health` reports whether the model, encoder and cleaning tools are loaded and returns the model version. |
| FR-4 | `Loan_percent_income` is used as supplied and calculated as Loan_amount / Income (2 decimals) only if blank (agreed 2026-12-16). |

### 2.2 Input checking (Pydantic)

| ID | Requirement |
|---|---|
| FR-5 | Pydantic models define each field's type, allowed categories and numeric range (for example Age 18 to 100, Credit_history_length greater than 0). |
| FR-6 | A bad request returns a clear error naming the field; in a batch, the error names the row. **[Confirm]** whether one bad row rejects the whole batch or only that row. |

### 2.3 Processing (same steps as training, in this order)

| ID | Requirement |
|---|---|
| FR-7 | Fix data-entry errors with the saved rule (Age >= 100 becomes 40, Employment_length >= 100 becomes 0). |
| FR-8 | Fill missing Employment_length and Interest_rate with the cleaning tools saved in the live bundle (the ones fitted for the live model) (age-group median table, overall median fallback, KNN imputer), never with values calculated from the new request. |
| FR-9 | Build the derived features: `is_eligible` (18 to 60), `age_employment_ratio`, `income_per_credit_year`, `age_group`. |
| FR-10 | Map the rating A to G to 7 to 1, convert Default to True/False, apply `preprocessor_for_encoding.pkl` to get the 28 model columns. |
| FR-11 | Score with the existing XGBoost `final_model.pkl`; read the threshold from `final_model_metadata.json` (currently 0.62), not from code. |

### 2.4 Output

| ID | Requirement |
|---|---|
| FR-12 | Each result returns: default score (0 to 1), recommendation (**reject** if score >= threshold, otherwise **approve**), model version and threshold used. |
| FR-13 | The score is described as a risk ranking, not a true probability (the model is class-weighted and not calibrated). |
| FR-14 | The decision is automatic, except credit history 0, which goes to manual review by the team (agreed 2026-12-16). |

### 2.5 Configuration (Hydra)

| ID | Requirement |
|---|---|
| FR-15 | Hydra holds all settings now hard-coded in notebooks: paths, split sizes, random seeds, model parameters, cost values (378 / 316), threshold rule, API settings. |
| FR-16 | A setting can be overridden from the command line without editing code. |

### 2.6 DVC pipeline and retraining

| ID | Requirement |
|---|---|
| FR-17 | A DVC pipeline reproduces the current notebook flow as stages: clean, split, feature building, encoding, training, evaluation. Notebooks 01 to 08 stay unchanged as reference. |
| FR-18 | The cleaning tools from notebook 02 (median table, imputer, replacement values) are fitted in the pipeline and saved as versioned artifacts. |
| FR-18a | **Bundle rule.** Every retraining refits the cleaning tools and the encoder on the new training data, and saves them in the same bundle as the new model. A model is only ever used with the cleaning tools and encoder from its own bundle; parts from different bundles are never combined. |
| FR-18b | The API loads one bundle as a single unit. Promoting a candidate switches the model, cleaning tools, encoder and threshold together; rolling back switches them together too. |
| FR-18c | If a bundle's parts do not belong together (for example a cleaning tool from another bundle), loading fails and the service reports "not loaded" instead of predicting. |
| FR-19 | Retraining produces a **candidate** model in its own location; it never overwrites the current `final_model.pkl`. |
| FR-20 | A candidate becomes the live model only by an explicit promotion step, after it meets the release rule in NFR-14. **[Confirm]** who approves. |
| FR-21 | Data and model files are tracked by DVC. **[Confirm]** remote storage location. |
| FR-21a | Retraining data comes from the logged requests joined with their actual outcomes (section 2.9). The first retraining cannot start until those outcomes exist (about 4 months after launch, plus enough rows). |
| FR-21b | **[Confirm]** retraining uses the original `credit_risk_dataset.csv` plus the new matured data, or the new data only. |
| FR-21c | A retrained candidate is evaluated on a time-based hold-out (the newest matured applicants), not only a random split, so it reflects how the model will be used. |

### 2.7 Experiment tracking (MLflow)

| ID | Requirement |
|---|---|
| FR-22 | Each training run logs parameters, metrics (ROC-AUC, PR-AUC, recall, precision, business cost), threshold, the data version and the model file. |
| FR-23 | The current model's results (test AUC 0.9411, cost Rs. 155,258) are recorded as the baseline for comparison. |
| FR-24 | **[Confirm]** whether the MLflow model registry is used, or tracking only. |

### 2.8 Drift monitoring (Evidently)

| ID | Requirement |
|---|---|
| FR-25 | An Evidently report compares a current dataset against the training data (reference) and flags drifted columns. |
| FR-26 | The current dataset for the drift report is taken from the logged requests (section 2.9), for a chosen time window, and compared with the training data. |
| FR-27 | The report is saved as a file and the result is logged in MLflow. |

### 2.8a Monitoring and retraining: situations and actions

Drift needs only the logged inputs; real outcomes arrive about 4 months later and are needed only to judge performance and to retrain. Drift or a performance drop is a signal for a person to review; **nothing retrains or promotes by itself** (see FR-19 and FR-20). All numeric limits below are proposals **[Confirm]**, not measured values.

| FR | Situation | How we notice | Action |
|---|---|---|---|
| FR-39 | **First months, no outcomes yet** | outcome-readiness count (NFR-23a) is below the minimum | Run drift and service checks only; make no performance claim; do not retrain. |
| FR-40 | **A few input columns drift** | Evidently report flags some columns | First check for a data or upstream bug; keep serving the live bundle; note it and watch the next report. No retrain. |
| FR-41 | **Many or key columns drift** (for example Income, Interest_rate, internal_credit_rating) | Evidently report | Review with the business; plan a retrain candidate; keep serving the live bundle until a candidate is promoted. |
| FR-42 | **Blank share rises sharply** (Employment_length or Interest_rate, compared with about 2.7% and 9.6% in the training data) | blank share of the logged inputs, in the report | Check the data source first. If it persists, the saved fill values no longer fit, so refit the cleaning tools in a retrain (FR-18a). |
| FR-43 | **Data-entry errors rise** (Age or Employment_length of 100 or more) | count of such values in the logged inputs | Check the data source; if it persists, review the fix rule (replacement values 40 and 0) before the next retrain. |
| FR-44 | **A new category appears** (for example a new Loan_intent) | rising count of 422 rejections naming that field | The API keeps rejecting it. If it recurs, add the category to the schema and include it in a retrain; never let it through silently. |
| FR-45 | **Reject rate or score distribution shifts sharply** | share of reject recommendations and score histogram | Investigate: it can be real drift or a bug. Compare with the drift report. |
| FR-46 | **Drift flagged but performance still fine** (outcomes available) | drift report plus outcome metrics | No retrain; keep watching. |
| FR-47 | **Outcomes available and performance drops** (for example AUC or recall clearly below the baseline of 0.9411 and 0.7257; margin **[Confirm]**) | metrics on matured rows | Start a retrain as a candidate (FR-19). |
| FR-48 | **Too few matured rows or defaults** | outcome-readiness count | Do not retrain; wait until the minimum is reached (section 2.9). |
| FR-49 | **Retrained candidate is not better** | `compare_to_baseline` fails the release rule (NFR-14) | Do not promote; keep the live bundle; record why in MLflow. |
| FR-50 | **Drift report cannot run** (no logged data in the window, or an error) | report job fails | Alert the owner; no action on the model. |
| FR-51 | **Bundle parts do not match or libraries differ** | load check (FR-18c) | Service reports "not loaded"; roll back to the previous bundle. |

### 2.9 Request logging and outcome collection (needed for retraining)

Why: the model can only be retrained on real customers whose result is known, i.e. who did or did not default. A loan's result is known only after time passes, so every request must be stored now and the outcome added later.

| ID | Requirement |
|---|---|
| FR-31 | Every `/predict` request, and every row of a `/predict_batch` request, is logged with: unique request ID, timestamp, the 11 raw inputs exactly as received, the default score, the recommendation, model version and threshold used. |
| FR-32 | Each logged row has a stable applicant/loan reference supplied by the caller (not a name or phone number), so the outcome can later be matched to the right row. **[Confirm]** the reference field. |
| FR-33 | The raw inputs are logged before cleaning and imputation, so retraining can apply the same (or a newer) cleaning to them. |
| FR-34 | Logging must not slow down or break prediction: if the log store is unavailable, the prediction is still returned and the failure is recorded in the service metrics. **[Confirm]** whether instead the request should be refused. |
| FR-35 | An outcome intake step accepts the actual result for a logged request (defaulted or not, and the date) as a file or a table, and joins it to the logged row by the reference in FR-32. |
| FR-36 | **[Confirm]** the outcome window is 4 months: a request becomes a training example only once its outcome is known after that window, and the definition of "default" (for example 90+ days late) is written down and matches the original dataset's `loan_status` as closely as possible. |
| FR-37 | The matured dataset (logged inputs + outcome) is a DVC-tracked file with its own version, which feeds the retraining stage. |
| FR-38 | Requests whose outcome is still unknown, or that were never matched, are kept in the log but excluded from training. |

Timeline: launch, then about 4 months until the first outcomes mature, then retraining as a candidate model (FR-19 to FR-20). **[Confirm]** the minimum number of matured rows, and of defaults among them, before a retrain is worth running.

Known limitation (bias): applicants the model rejects usually get no loan, so their real outcome never exists. Training only on approved applicants teaches the model about a narrower group than the one it scores, which can make later versions look better than they are. **[Confirm]** how this is handled (for example approving a small random sample for outcome tracking, which is a business and legal decision, or accepting the limitation and monitoring it).

### 2.10 Delivery

| ID | Requirement |
|---|---|
| FR-28 | A Docker image contains the API, the model, encoder and cleaning artifacts with pinned dependencies, and starts with one command. |
| FR-29 | GitHub Actions runs on each push or pull request: install, tests, build the Docker image. |
| FR-30 | **[Confirm]** the cloud provider and service type; the pipeline deploys the image there. **[Confirm]** whether deploy runs automatically on merge or by manual trigger. |

## 3. Non-functional requirements (what we promise customers)

Targets below are proposals to confirm, not measured results.

### 3.1 Security

| ID | Requirement |
|---|---|
| NFR-1 | All traffic over HTTPS (TLS). |
| NFR-2 | Collect and log only the fields the model needs plus the reference in FR-32; no address or national ID. A phone number and email are stored for login only (agreed 2026-12-16) and never go to the model. |
| NFR-3 | Pickle files are loaded only from a trusted, access-controlled artifact location (an untrusted pickle can run attacker code). |
| NFR-4 | Dependencies pinned and scanned for known vulnerabilities; secrets never stored in the repository (use CI and cloud secret stores). |
| NFR-5 | Request size and batch size limits. |
| NFR-5a | The request log and outcome data hold financial details about real people: stored encrypted at rest, with access limited to named people, and never committed to the Git repository (DVC remote only). |
| NFR-5b | **[Confirm]** how long logs are kept, and how a deletion request from a customer is handled. |
| NFR-6 | Customers and team members log in; a customer sees only their own data. Until login is built, the API runs only on the local computer. |

### 3.2 Reliability and availability

| ID | Requirement |
|---|---|
| NFR-7 | **[Confirm]** availability target, for example 99.5% monthly. |
| NFR-8 | The service fails safely: bad input gives a clear error, a model-loading failure gives "service unavailable", and the service never returns a made-up score. |
| NFR-9 | The same input always gives the same score (a test confirms it). |
| NFR-10 | Rollback to the previous image and model version is possible within minutes. |

### 3.3 Performance and scalability

| ID | Requirement |
|---|---|
| NFR-11 | **[Confirm]** proposed: single prediction within 200 ms at the 95th percentile; to be measured before the target is accepted. |
| NFR-12 | The model is loaded once at start-up, not per request, and the service is stateless so more copies can be added. **[Confirm]** expected request volume. |

### 3.4 Accuracy and fairness

| ID | Requirement |
|---|---|
| NFR-13 | Baseline on the held-out test set: ROC-AUC 0.9411, recall 0.7257, precision 0.9754, business cost Rs. 155,258. |
| NFR-14 | A candidate model is promoted only if it is not clearly worse than the baseline (**[Confirm]** exact rule, for example AUC not lower and cost not higher on the same held-out test set). |
| NFR-15 | Fairness stays a manual check in notebook 07 for each candidate (equalized-odds gap across age groups under 0.10; current 0.0453). It is not automated now. |
| NFR-16 | **[Confirm]** the error costs (Rs. 378 missed defaulter, Rs. 316 wrongly rejected applicant) are approved by the business, because they set the threshold. |

### 3.5 Maintainability and reproducibility

| ID | Requirement |
|---|---|
| NFR-17 | Dependency versions are pinned (including `pandas<3`) so the saved model loads the same everywhere. |
| NFR-18 | Code lives in a package; notebooks are kept as reference only. |
| NFR-19a | The fixed-applicant and held-out parity tests are tied to a specific bundle: for bundle `v1` the scores and AUC 0.9411 must match (tiny tolerance); for a retrained bundle they are re-recorded from that bundle, and the model itself is judged only by the release rule in NFR-14, never by equality with 0.9411. |
| NFR-19 | Tests cover: input validation, cleaning, derived features, encoder output (28 columns in the right order), scoring, the three endpoints, and a fixed set of test applicants whose scores match the current held-out results. |
| NFR-20 | Running the DVC pipeline twice with the same data and config gives the same result (fixed seeds). |
| NFR-21 | Every model can be traced to its code version, data version, config and MLflow run. |

### 3.6 Observability

| ID | Requirement |
|---|---|
| NFR-22 | The platform provides basic service metrics (up/down, error count, response time) through the cloud service. |
| NFR-23 | Drift reports (FR-25) are reviewed on a schedule. **[Confirm]** frequency and owner. |
| NFR-23a | Track how many logged requests have a known outcome, so the team can see when enough data has matured for retraining. |

### 3.7 Compliance and ethics

| ID | Requirement |
|---|---|
| NFR-24 | **[Confirm]** legal review of age-based inputs (`age_group`, `is_eligible`, `age_employment_ratio`) before launch. |
| NFR-25 | **[Confirm]** your compliance team checks the applicable lending and data-protection rules; I have not verified any specific rule. |
| NFR-26 | **Remaining gap from the out-of-scope items:** with no per-prediction explanation, the service cannot show a rejected applicant the reasons for the decision. If regulation needs this, the scope must be revisited before launch. (The request log in section 2.9 does give an audit trail of what was scored.) |
| NFR-27 | **[Confirm]** your compliance team approves storing applicant data and outcomes for model training, and informs customers where the law requires it. |

## 4. Decisions needed from you

1. Credit officer recommendation or automatic decision? (FR-14)
2. `Loan_percent_income` supplied or calculated? (FR-4)
3. One bad row in a batch: reject all or only that row; maximum batch size. (FR-2, FR-6)
4. Cloud provider, deploy trigger, and DVC remote storage. (FR-21, FR-30)
5. Who approves promotion of a retrained model, and the exact release rule. (FR-20, NFR-14)
6. How often drift reports are reviewed, and by whom. (NFR-23)
6d. The limits in section 2.8a (how much drift, blank rise or performance drop counts as a trigger) and who reviews each situation. (FR-39 to FR-51)
6a. Applicant reference field, outcome definition of "default", and the 4-month window. (FR-32, FR-36)
6b. Minimum matured rows and defaults before retraining; retrain on old + new data or new only. (FR-21b, section 2.9)
6c. How to handle the rejected-applicants bias, log retention, and what the log does if its store is down. (FR-34, NFR-5b, section 2.9)
7. MLflow: tracking only or registry too. (FR-24)
8. Expected volume, response-time and availability targets. (NFR-7, NFR-11, NFR-12)
9. Interim protection for the API without auth, and whether skipping explanations is acceptable for launch. (NFR-6, NFR-26)
10. Approval of the cost assumptions and of using age-based features. (NFR-16, NFR-24)

## 5. How this connects to the current project gaps

| Requirement | Current gap |
|---|---|
| FR-7, FR-8, FR-18 | Cleaning tools are not saved yet |
| FR-9 to FR-11 | No single raw-to-prediction function |
| FR-5, FR-6 | No input validation |
| FR-15, FR-16 | Threshold, costs, paths and seeds are hard-coded in notebooks |
| FR-17 to FR-21 | No DVC; `data/`, `artifacts/`, `reports/` are in `.gitignore`; stale files to clean |
| FR-22 to FR-24 | Metrics exist only as JSON files |
| FR-25 to FR-27 | Drift runs only in notebook 08 (own class, not Evidently) |
| FR-31 to FR-38 | No request log, no outcome intake and no matured dataset exist; the current data has no time order or outcome beyond the original `loan_status` |
| FR-28, FR-29, NFR-17 to NFR-19 | No Dockerfile, no `requirements.txt`, no tests, no CI |
