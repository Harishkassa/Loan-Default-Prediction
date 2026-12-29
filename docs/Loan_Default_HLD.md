# Loan Default Prediction: High-Level Design (HLD)

> **Updated 2026-12-16:** login, a customer database, loan rules, team review and web pages are now in scope. `Loan_Default_Customer_Flow.md` describes them and wins where this document disagrees.

Draft v1. It follows `Loan_Default_Requirements.md` (v3). This is a design on paper only: nothing has been built or changed in your project.
Items marked **[Confirm]** are choices that are yours to make. The cloud provider is not decided, so the design uses neutral terms (container service, object storage, database).

---

## 1. The system in one picture

```
                         (1) PREDICT  (every day, real time)
 ┌──────────┐   JSON    ┌────────────────────────────────────────────┐
 │  Client  │ ────────► │            PREDICTION API (Docker)         │
 │ (bank    │           │  1 Pydantic checks                         │
 │  system) │ ◄──────── │  2 Clean + fill missing (saved tools)      │
 └──────────┘  score +  │  3 Build features + encode                 │
               decision │  4 XGBoost score → reject if ≥ 0.62        │
                        └───────────────┬────────────────────────────┘
                                        │ log every request
                                        ▼
                        ┌───────────────────────────────┐
                        │   REQUEST LOG  (database)     │
                        │ inputs, score, decision,      │
                        │ model version, loan reference │
                        └───────┬───────────────┬───────┘
                                │               │
            (3) WAIT ~4 MONTHS  │               │ (4) MONITOR
                                ▼               ▼
        ┌──────────────────────────┐    ┌────────────────────┐
        │ OUTCOME INTAKE           │    │ EVIDENTLY DRIFT    │
        │ actual default / not,    │    │ logged data vs     │
        │ joined by loan reference │    │ training data      │
        └────────────┬─────────────┘    └─────────┬──────────┘
                     ▼                            ▼
        ┌──────────────────────────┐        drift report
        │ MATURED DATASET (DVC)    │        (file + MLflow)
        └────────────┬─────────────┘
                     │
                     ▼          (2) RETRAIN  (when enough data)
   ┌────────────────────────────────────────────────────────────┐
   │ DVC PIPELINE  clean → split → features → encode → train →  │
   │ evaluate        config: Hydra      tracking: MLflow        │
   └────────────────────────────┬───────────────────────────────┘
                                ▼
                     CANDIDATE MODEL  (separate file)
                                │ better than current + approved by a person
                                ▼
                     PROMOTE → GitHub Actions → new Docker image → cloud deploy
```

There are four flows: **predict**, **retrain**, **wait for outcomes**, **monitor**. Sections 3 to 6 explain each one.

---

## 2. Components and what each one does

| # | Component | Job | Built with |
|---|---|---|---|
| 1 | Prediction API | `/health`, `/predict`, `/predict_batch`; runs the whole raw-to-score chain | FastAPI, Pydantic |
| 2 | Serving artifacts | `final_model.pkl`, `preprocessor_for_encoding.pkl`, new cleaning tools `.pkl`, `final_model_metadata.json` (threshold 0.62) | files inside the image |
| 3 | Request log | Stores every request and its result for audit and retraining | database or object storage **[Confirm]** |
| 4 | Outcome intake | Adds the real result (defaulted or not) to each logged request | a script run on a file or table |
| 5 | Training pipeline | Rebuilds the model from data in fixed, repeatable stages | DVC stages, Hydra config |
| 6 | Experiment tracking | Records parameters, metrics and model files of every run | MLflow |
| 7 | Drift monitor | Checks whether new applicants look different from training data | Evidently |
| 8 | Delivery pipeline | Tests, builds the image, deploys | GitHub Actions, Docker, cloud |
| 9 | Notebooks 01 to 08 | Stay as they are, reference only (fairness check 07 is still run by hand) | Jupyter |

---

## 3. Flow 1: a prediction (real time)

```
Request ─► 1 Validate ─► 2 Fix errors ─► 3 Fill blanks ─► 4 Derived features
                          (Age≥100→40)    (saved tools)    (is_eligible, ratios,
                          (Emp≥100→0)                       age_group)
   ─► 5 Map rating, Default ─► 6 Encode (28 cols) ─► 7 XGBoost ─► 8 Compare to 0.62
                                                                        │
                       Response: score, approve/reject, model version ◄─┘
                                                │
                                                └─► 9 Write to request log (must not block the reply)
```

| Rule | Why |
|---|---|
| Steps 2 to 6 use saved training tools, never numbers taken from the new request | the model must see data prepared exactly like in training |
| Model and tools load once at start-up | fast replies; no disk read per request |
| Logging failure does not stop the reply **[Confirm]** | a log problem should not reject a customer |
| API holds no state | extra copies can be added when traffic grows |

---

## 4. Flow 2 and 3: waiting for outcomes, then retraining

```
 Day 0          Month 4                 Month 4+                       Later
 request ─────► outcome known ───────► matured dataset ──► retrain ──► candidate model
 is logged      (defaulted or not)      (inputs + outcome)  (DVC)       │
                                                                       ▼
                                          compare with current model on the newest customers
                                                                       │
                                                    not worse + person approves ─► promote
```

| Step | What happens |
|---|---|
| 1 | Each request is saved with a loan reference (not a name or phone number). |
| 2 | After the 4-month window, the real outcome is added using that reference **[Confirm]** the definition of "default". |
| 3 | Rows with a known outcome form a versioned dataset; rows without one stay out of training. |
| 4 | DVC retrains; MLflow records the run. |
| 5 | The candidate is tested on the newest customers and compared with the current model (baseline AUC 0.9411, cost Rs. 155,258). |
| 6 | The current `final_model.pkl` is never overwritten; a person promotes the candidate. |
| 7 | **Bundle rule:** retraining refits the cleaning tools and encoder too, and saves them with the new model in one bundle. The API always uses a model together with the cleaning tools from its own bundle, and promotion or rollback switches the whole bundle. |

**Limit to remember:** rejected applicants usually get no loan, so they have no outcome. Training only on approved customers can make a new model look better than it is **[Confirm]** how to handle this.

---

## 5. Flow 4: monitoring

| What | How | Output |
|---|---|---|
| Data drift | Evidently compares a time window of logged requests with the training data | report file, also logged in MLflow |
| Service health | the cloud service's own metrics (up/down, errors, response time) | cloud dashboard |
| Outcome readiness | count of logged requests that now have an outcome | tells you when retraining is possible |
| Fairness | stays manual: run notebook 07 on each candidate | `fairness_report.json` |

---

## 6. Flow 5: release (code to cloud)

```
 Developer ─► push to GitHub ─► GitHub Actions: install ─► tests ─► build Docker image
                                                                        │
                                  pinned libraries + model + tools      ▼
                                                              cloud container service
                                                                        │
                                                       /health check ◄──┘
```

A model change goes through the same path: a promoted model becomes a new image version, so rolling back means redeploying the previous image. **[Confirm]** whether deploy runs automatically on merge or by a manual trigger.

---

## 7. Where data and files live

| Data | Location | Versioned by |
|---|---|---|
| Code, config, `dvc.yaml` | Git (GitHub) | Git |
| Raw and matured data, model files | storage behind DVC **[Confirm]** | DVC |
| Experiment runs and metrics | MLflow store | MLflow |
| Request log and outcomes | log store (encrypted, restricted access) | date and model version in each row |
| Running model | inside the Docker image | image tag |

Applicant data never goes into Git.

---

## 8. Proposed repository layout (not created)

```
project/
├── src/loan_default/     api.py, schemas.py, cleaning.py, features.py, predict.py, train.py, evaluate.py, drift.py
├── conf/                 Hydra settings (paths, seeds, costs 378/316, params, threshold rule)
├── tests/
├── dvc.yaml              pipeline stages
├── Dockerfile
├── .github/workflows/    CI
├── requirements.txt      pinned (includes pandas<3)
└── multiple_stage_notebooks/   existing notebooks, unchanged
```

---

## 9. Security and risks

| Item | Design position |
|---|---|
| Transport | HTTPS only |
| Login/auth | customer and team logins; local only until login is built |
| Stored applicant data | encrypted, named-person access, retention period **[Confirm]** |
| Pickle files | loaded only from the image built by CI, not from user input |
| Secrets | in GitHub and cloud secret stores, not in code |
| Per-prediction explanations | out of scope, so rejected applicants cannot be given reasons; check with compliance |
| Age-based features | need a legal check before launch |

---

## 10. Build order (when you say start)

Replaced by `Loan_Default_Customer_Flow.md` section 8; kept for reference.

| Phase | Work | Result |
|---|---|---|
| 1 | Save the cleaning tools; write one `predict()` function with validation; pin libraries; write tests | model usable outside notebooks |
| 2 | FastAPI endpoints, request log, Docker | working local service |
| 3 | GitHub Actions and cloud deploy | live service |
| 4 | Hydra config and DVC pipeline | repeatable training |
| 5 | MLflow tracking, Evidently report | tracking and monitoring |
| 6 | Outcome intake and retraining, after about 4 months of data | first candidate model |

Phases 1 to 3 give a live service; phases 4 to 6 can follow while data collects.

---

## 11. Open decisions that affect this design

1. Cloud provider and service type; database or storage for the request log.
2. Log behaviour if its store is down (reply anyway, or refuse).
3. Who approves promotion of a retrained model.
4. Definition of "default" and the minimum rows before retraining.
5. How to handle applicants who are rejected and so have no outcome.
6. Interim protection for the open API.
