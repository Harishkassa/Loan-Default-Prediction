# Gaps Register: to fix in the build phase

> **Updated 2026-12-16:** login, a customer database, loan rules, team review and web pages are now in scope. `Loan_Default_Customer_Flow.md` describes them and wins where this document disagrees.

Every gap mentioned so far, in one place. G1, G2, G4 and G5 are closed.
Phases match the build order in `Loan_Default_HLD.md` (section 10).

Status: `[ ]` open, `[x]` closed.

---

## A. Blocks inference (fix first, Phase 1)

| ID | Gap | Where it shows | Fix in build |
|---|---|---|---|
| G1 | [x] Cleaning tools are not saved: age-group median table, overall median fallback, KNN imputer with its scaler, replacement values (Age >= 100 becomes 40, Employment_length >= 100 becomes 0) | notebook 02 | Refit on the same training rows (no model retraining) and save as a versioned `.pkl` |
| G2 | [x] Feature logic is only in notebook cells: `is_eligible`, `age_employment_ratio`, `income_per_credit_year`, `age_group`, rating map A to G, Default to True/False | notebooks 04, 05 | One shared module used by both training and the API |
| G3 | [ ] No single raw-to-prediction function | `__init__.py` only imports libraries | One `predict()` chain: validate, clean, features, encode, score, threshold |
| G4 | [x] No input validation; `income_per_credit_year` divides by Credit_history_length with no zero guard | whole project | Pydantic schemas with allowed categories and ranges; Credit_history_length above 0 |
| G5 | [x] No `requirements.txt`; project breaks on pandas 3.x; pickles depend on exact library versions; versions on your computer never read | project root | Pin versions (`pandas<3`), test that saved files load in the pinned environment |

## B. Missing tooling (Phases 2 to 5)

| ID | Gap | Phase |
|---|---|---|
| G6 | [ ] No API code (`/health`, `/predict`, `/predict_batch`), no `src/` package | 2 |
| G7 | [ ] No request log, so no data for retraining | 2 |
| G8 | [ ] No tests (input checks, cleaning, features, 28-column encoder order, endpoints, fixed test applicants matching held-out results) | 1 to 2 |
| G9 | [ ] No Dockerfile | 2 |
| G10 | [ ] No GitHub Actions CI and no cloud deploy | 3 |
| G11 | [ ] No Hydra config: threshold 0.62, costs 378 / 316, paths, seeds, model parameters are hard-coded in notebook cells | 4 |
| G12 | [ ] No DVC; `data/`, `artifacts/`, `reports/` are in `.gitignore` | 4 |
| G13 | [ ] No MLflow; metrics exist only as JSON files | 5 |
| G14 | [ ] Drift runs only in notebook 08 with its own class, not Evidently | 5 |
| G15 | [ ] No outcome intake, no matured dataset, no retraining stage; the first retrain needs about 4 months of logged data | 6 |
| G16 | [ ] Monitoring and retraining rules (situations and actions, `Loan_Default_Requirements.md` section 2.8a) are written but not built: blank-share and out-of-range counts, rejected-category count, reject-rate and score-shift checks, performance check on matured rows | 5 to 6 |

## C. Decisions only you can make

| ID | Decision | Affects |
|---|---|---|
| D1 | [ ] Error costs Rs. 378 (missed defaulter) and Rs. 316 (wrongly rejected applicant): are they approved? | threshold, model choice |
| D2 | [ ] Legal and compliance check of age-based inputs (`age_group`, `is_eligible`, `age_employment_ratio`) | launch |
| D3 | [ ] Compliance approval to store applicant data and outcomes for training; log retention; customer deletion requests | logging |
| D4 | [x] Credit officer recommendation or automatic decision? **Automatic, except credit history 0** | API wording, compliance |
| D5 | [x] `Loan_percent_income` supplied or calculated by the API? **Supplied; calculated if blank** | API schema |
| D6 | [ ] Batch rules: one bad row rejects the whole batch or only that row; maximum batch size | API |
| D7 | [ ] Cloud provider, service type, deploy trigger (automatic on merge or manual), DVC remote storage, log store | delivery |
| D8 | [ ] Who approves promotion of a retrained model; exact release rule against the baseline (AUC 0.9411, cost Rs. 155,258) | retraining |
| D9 | [ ] Definition of "default" for outcomes (for example 90+ days late) and the 4-month window | retraining |
| D10 | [ ] Minimum matured rows and defaults before a retrain; retrain on old plus new data or new only | retraining |
| D11 | [ ] How to handle rejected applicants who never get an outcome (training only on approved customers biases later models) | retraining |
| D12 | [ ] What the log does if its store is down: reply anyway or refuse | API |
| D13 | [x] Interim protection for the API while login is out of scope (anyone with the URL can call it). **Login added to scope; local only until then** | security |
| D14 | [ ] Whether skipping per-prediction explanations is acceptable (rejected applicants cannot be given reasons) | compliance |
| D15 | [ ] Drift report review frequency and owner; MLflow tracking only or registry too | monitoring |
| D17 | [ ] Limits that count as a retrain trigger (drift, blank-share rise, performance drop) and who reviews each situation (requirements section 2.8a) | monitoring |
| D16 | [ ] Availability, response-time and request-volume targets (200 ms and 99.5% are only proposals, never measured) | performance |

## D. Modelling items noted earlier

| ID | Gap | Note |
|---|---|---|
| M1 | [ ] Score is not calibrated (class weights), so it ranks risk but is not a true probability | use only for ranking and the 0.62 cut-off, or calibrate later |
| M2 | [ ] Random Forest overfits (train/validation gap about 0.056) | not the selected model |
| M3 | [ ] 60+ age group has only 16 test rows, merged into 46-60 for fairness | fairness numbers for that group are weak |
| M4 | [ ] Whether the grid search is fully seeded was not verified | small run-to-run differences possible (AUC moved from 0.9435 to 0.9411 between runs) |
| M5 | [ ] Replacing Age >= 100 with 40 and Employment_length >= 100 with 0 is a judgment call (7 rows) | review with the business |
| M6 | [ ] 70/30 split calls `train_test_split` twice (clean and raw paths) and relies on identical row order and seed | fragile; make it one call in the pipeline |
| M7 | [ ] Notebook 02 computes `upper_limit_income_test` from test rows (used only for a count, not for capping) | harmless, but breaks the train-only rule if reused |
| M8 | [ ] The capped path (credit_score, WOE, high_risk_flag) saves no WOE maps or score model | only matters if the capped path is ever served; final model does not use it |

## E. Housekeeping

| ID | Gap |
|---|---|
| H1 | [ ] Stray file `sdd` in the project root (saved `git diff` output); candidate to delete or ignore |
| H2 | [ ] `.gitignore` names `/notebooks/catboost_info`; real folders are `multiple_stage_notebooks/catboost_info` and `reports/catboost_info` |
| H3 | [ ] One-line README; no explanation of how to run anything |
| H4 | [ ] Stale artifacts: `artifacts/models/metadata.json` (old Random Forest), `fairness_optimizer_NOT_ADOPTED.pkl` (60 MB), `artifacts/features/X_train.json`, `artifacts/features/train_cat_features.json`; archive, do not delete without asking |
| H5 | [ ] Stale files in `data/processed/` not confirmed one by one; compare against your folder before cleaning |
| H6 | [ ] Notebook 03 (EDA) is heavy (about 1.5 MB of outputs) and was not examined in depth |

## F. Documents I gave you that need correcting before reuse

| ID | Document | Problem |
|---|---|---|
| F1 | [ ] `CLAUDE.md`, `STARTER_PROMPT.md`, `Loan_Default_Review_Report.md` | Carry the old numbers (threshold 0.63, ROC-AUC 0.9435, cost 156,212, equalized-odds gap 0.0433). Live artifacts say threshold 0.62, ROC-AUC 0.9411, cost Rs. 155,258, gap 0.0453 |
| F2 | [ ] `Loan_Default_Project_Documentation.md`, section 6 | The list of stale files in `data/processed/` is partly guessed from earlier listings (for example notebook 05 writes `train_df_transformed.csv`) |

## G. Not verified so far

- Library versions on your computer (the shell there was unavailable).
- `git status` and the remote state.
- Notebook 03 in depth.
- Any latency, availability or load figure (none measured).
- Any specific lending or data-protection rule.

## H. Rules to keep during the build

- Do not overwrite `final_model.pkl`; retraining writes a separate candidate; archive instead of deleting; ask before any destructive action.
- Notebooks 01 to 08 stay unchanged as reference.
- Start with G1 to G5; do not start DVC, MLflow, Hydra or deployment before those are done and you say go.
