# Loan Default Prediction: Data Flow

> **Updated 2026-12-16:** login, a customer database, loan rules, team review and web pages are now in scope. `Loan_Default_Customer_Flow.md` describes them and wins where this document disagrees.

Two flows: **training** (dataset to saved model) and **inference** (new applicant to prediction).
Numbers come from the live run on your computer (notebooks 01 to 08). Nothing in your project was changed.

Status key: **Ready** = output saved as a file. **Gap** = works in the notebook but is not saved or reusable. **To build** = new code, not written yet.

---

## 1. Both flows at a glance

```
TRAINING                                          INFERENCE (one new applicant)

1 Raw dataset (32,581 rows)                       1 JSON, 11 fields
        │                                                 │
2 Dedupe + split 80/20                            2 Validate (Pydantic)
        │                                                 │
3 Clean (fit on train)   ──saves──► CLEANING TOOLS ──►  3 Clean with saved tools
        │                           (GAP: not saved)       │
4 Build features         ──saves──► FEATURE CODE   ──►  4 Build features
        │                           (GAP: in notebooks)    │
5 Encode (fit on 18,152) ──saves──► preprocessor_    ──►  5 Encode (transform only)
        │                           for_encoding.pkl       │
6 Train + pick threshold ──saves──► final_model.pkl  ──►  6 Score (predict_proba)
        │                                                  │
7 Test once (6,484 rows) ──saves──► final_model_     ──►  7 Compare with threshold 0.62
        │                           metadata.json          │
8 Save artifacts                                          8 Respond + log
```

The middle names are the files that connect the two flows: training writes them, inference loads them.

---

## 2. Training flow

| # | Step | Notebook | In | Out | Status |
|---|---|---|---|---|---|
| 1 | Raw dataset | 01 | `credit_risk_dataset.csv` | `df.csv`, 12 renamed columns | Ready |
| 2 | Remove duplicates and split | 02 | `df.csv` | 25,932 train rows, 6,484 test rows | Ready |
| 3 | Clean (fit on train only) | 02 | train rows with blanks and errors | table with no blanks | **Gap** |
| 4 | Build features | 04, 05 | clean table | 14 model input columns | **Gap** |
| 5 | Encode | 05 | 14 columns | 28 numeric columns, `preprocessor_for_encoding.pkl` | Ready |
| 6 | Train and pick threshold | 06 | encoded fit rows, validation rows | tuned XGBoost, threshold 0.62 | Ready |
| 7 | Test once | 06 (8.1) | 6,484 test rows | final metrics | Ready |
| 8 | Save artifacts | 06, 07, 08 | model, encoder, settings | files in `artifacts/models/` | Ready |

### What happens in each step

1. **Raw dataset.** 32,581 loans, 21.8% defaulted. 895 blank Employment_length, 3,116 blank Interest_rate, 5 ages and 2 employment lengths of 100 or more (entry errors). Columns are renamed; the raw file is never edited.
2. **Split.** 165 duplicates removed (32,416 left). 80/20 stratified split, seed 42. The 6,484 test rows are locked away until step 7.
3. **Clean.** Blank Employment_length gets the median of the applicant's age group (overall training median if the group has none). Other blanks (Interest_rate) are filled by a KNN imputer (5 neighbours, scaled). Age of 100 or more becomes 40; Employment_length of 100 or more becomes 0. All numbers come from training rows only. **Gap:** these tools exist only in the notebook's memory.
4. **Build features.** New columns `is_eligible` (age 18 to 60), `age_employment_ratio`, `income_per_credit_year`, `age_group`. Rating A to G becomes 7 to 1; Default Y/N becomes True/False. Age itself is not a model column. **Gap:** the logic sits in notebook cells, not in importable functions.
5. **Encode.** The training rows are split again 70/30: 18,152 fit rows and 7,780 validation rows (seed 32). One-hot encodes Home_ownership, Loan_intent, Default, is_eligible and age_group; nine numeric columns pass through unchanged. Fitted on the 18,152 fit rows only. Output: 28 columns.
6. **Train and pick threshold.** XGBoost, CatBoost and Random Forest are tuned by grid search on the fit rows. Each model's threshold is the one with the lowest cost on the validation rows (missed defaulter Rs. 378, wrongly rejected applicant Rs. 316). XGBoost wins: 100 trees, depth 8, learning rate 0.1, scale_pos_weight 2, threshold 0.62.
7. **Test once.** On the 6,484 test rows: ROC-AUC 0.9411, PR-AUC 0.8984, recall 0.7257, precision 0.9754. Of 1,418 defaulters, 1,029 caught and 389 missed; of 5,066 good applicants, 26 wrongly rejected. Business cost Rs. 155,258.
8. **Save.** `final_model.pkl`, `final_model_metadata.json` (threshold, parameters, costs, metrics), `preprocessor_for_encoding.pkl`. Notebooks 07 (fairness) and 08 (drift) run afterwards and write `fairness_report.json` and `drift_report.json`.

---

## 3. Inference flow

| # | Step | In | Out | Status |
|---|---|---|---|---|
| 1 | New applicant arrives | JSON, 11 fields | raw record | To build |
| 2 | Validate | raw record | checked record or error naming the field | To build |
| 3 | Clean with saved tools | checked record | record with no blanks | **Gap** |
| 4 | Build features | clean record | 14 columns | **Gap** |
| 5 | Encode with saved encoder | 14 columns | 28 numeric columns | Ready |
| 6 | Score | 28 columns | score 0 to 1 | Ready |
| 7 | Apply threshold | score | approve or reject | Ready |
| 8 | Respond and log | score, decision | response + one log row | To build |

### What happens in each step

1. **Arrives.** `POST /predict` (one applicant) or `POST /predict_batch` (a list). Fields: Age, Income, Home_ownership, Employment_length, Loan_intent, internal_credit_rating, Loan_amount, Interest_rate, Loan_percent_income, Default, Credit_history_length. Employment_length and Interest_rate may be blank.
2. **Validate.** Types, allowed categories and ranges. Credit_history_length must be above 0, because `income_per_credit_year` divides by it.
3. **Clean.** The same fixes and fills as training step 3, using the saved medians and imputer. Never calculated from the new request. **Gap:** blocked until training saves these tools.
4. **Features.** Same four new columns, rating map and Default conversion as training, ideally from one shared function used by both flows. **Gap:** code is still in notebook cells.
5. **Encode.** Loads `preprocessor_for_encoding.pkl` and only transforms (never refits). The 28 columns must match the model's names and order exactly.
6. **Score.** `final_model.pkl` is loaded once at start-up; `predict_proba` gives the default score. It ranks risk and is not a true probability (the model was trained with extra weight on defaulters).
7. **Threshold.** Read from `final_model_metadata.json` (currently 0.62). Score of 0.62 or more is a reject recommendation; below is approve.
8. **Respond and log.** Response: score, recommendation, model version, threshold. The request is logged with its raw inputs, score, decision and a loan reference, so the real outcome can be added after about 4 months and used for retraining.

---

## 4. The files that connect the two flows

| Shared item | Written by (training) | Used by (inference) | Status |
|---|---|---|---|
| Cleaning tools (age-group medians, overall median, KNN imputer, replacement values 40 and 0) | step 3 | step 3 | **Gap: not saved** |
| Feature code (4 new columns, rating map, Default conversion) | step 4 | step 4 | **Gap: in notebooks only** |
| `preprocessor_for_encoding.pkl` | step 5 | step 5 | Ready |
| `final_model.pkl` | steps 6 and 8 | step 6 | Ready |
| `final_model_metadata.json` (threshold 0.62) | step 8 | step 7 | Ready |

**Why it matters:** if inference cleans or encodes an applicant even slightly differently from training, the model sees numbers it was never trained on, and the score is wrong without any error message. The two Gap rows are the only things that block a faithful inference flow today.

---

## 5. Where the flows meet again later (retraining)

```
Inference step 8 (log row)  ──► wait ~4 months ──► add real outcome (defaulted or not)
        ──► matured dataset ──► training flow (steps 2 to 8) ──► candidate model
        ──► compared with current model ──► promoted only by a person
```

The current `final_model.pkl` is never overwritten by retraining. See `Loan_Default_Requirements.md` (section 2.9) and `Loan_Default_HLD.md`.

---

## 6. Interactive version

The same flows as clickable cards (tabs: Training, Inference, Both together) are in the artifact `Loan default data flow`.
