# Loan Default Prediction: Project Inspection and Documentation

Inspection only. Nothing was retrained, edited, deleted or installed in the project. The live files were read from your computer on 2026-12-15 (notebooks, metadata, saved models, preprocessors, splits, reports). The saved model was loaded and scored (inference only) to check it against its own metadata.

## 0. Current state in one view

| Item | Value (live files on your computer) |
|---|---|
| Final model | XGBoost classifier, threshold **0.62** |
| Held-out test set (6,484 rows) | ROC-AUC 0.9411, PR-AUC 0.8984, precision 0.9754, recall 0.7257, F1 0.8322, accuracy 0.936, business cost Rs. 155,258 |
| Confusion matrix (test) | TN 5040, FP 26, FN 389, TP 1029 |
| Fairness (age group) | equalized-odds gap 0.0453, demographic-parity gap 0.0403 (limit 0.10), no correction applied |
| Drift (train vs test) | 0 of 12 columns drifted |
| Trained | 2026-12-06 07:09 UTC (full grid search was re-run; `RUN_GRID_SEARCH = True` in notebook 06) |

**Note:** these numbers supersede the earlier ones I gave (threshold 0.63, AUC 0.9435). Those came from my cloud run using saved parameters; you then re-ran notebook 06 with the full grid search, which picked different XGBoost parameters. The `CLAUDE.md` I generated earlier still carries the old numbers and should be updated.

**Verified this session:** the saved `final_model.pkl`, fed `raw_X_holdout.csv` through `preprocessor_for_encoding.pkl`, reproduces the metadata exactly (AUC 0.9411, 389 FN / 26 FP, cost 155,258), the encoded columns equal the model's 28 feature names, and `fair_prediction.npy` equals the model's decisions at 0.62.

## 1. Folder and file layout

```
project/
├── .gitignore, README.md (one line), .vscode/settings.json, sdd (stray file, see section 9)
├── data/
│   ├── raw/credit_risk_dataset.csv                (never modified)
│   └── processed/                                  (~33 CSVs, several stale)
├── artifacts/
│   ├── features/   categorical_cols.json, raw_train_cat_features.json, train_cat_features.json (stale), X_train.json (stale)
│   ├── models/     final_model.pkl, final_model_metadata.json, preprocessor_for_encoding.pkl, preprocessor.pkl,
│   │               {xgb,catb,rf}_final_model.pkl + _metadata.json, fairness_report.json,
│   │               fairness_optimizer_NOT_ADOPTED.pkl (old), metadata.json (old)
│   ├── predictions/ fair_prediction.npy
│   └── splits/     x_y_splits.npz
├── multiple_stage_notebooks/   __init__.py (import hub only) + notebooks 01 to 08 + catboost_info/
├── reports/        drift_report.json, catboost_info/
└── .git/           branches main and dev
```

There is no `requirements.txt`, config, tests, `src/` package, Dockerfile, DVC or MLflow setup. Python 3.13.2 (notebook kernel metadata).

## 2. Dataset structure

Source: `data/raw/credit_risk_dataset.csv`, 32,581 rows x 12 columns, 21.82% positive class (`loan_status` = 1 means default).

| Raw column | Renamed to (notebook 01) | Type | Notes |
|---|---|---|---|
| person_age | Age | int | min 20, max 144 (5 rows >= 100 are data-entry errors) |
| person_income | Income | int | 4,000 to 6,000,000 (very skewed) |
| person_home_ownership | Home_ownership | text | RENT, MORTGAGE, OWN, OTHER |
| person_emp_length | Employment_length | float | 895 nulls; max 123 (2 rows >= 100 are errors) |
| loan_intent | Loan_intent | text | 6 categories |
| loan_grade | internal_credit_rating | text | A to G |
| loan_amnt | Loan_amount | int | 500 to 35,000 |
| loan_int_rate | Interest_rate | float | 3,116 nulls; 5.42 to 23.22 |
| loan_status | Loan_status | int | target |
| loan_percent_income | Loan_percent_income | float | 0 to 0.83 |
| cb_person_default_on_file | Default | Y/N | previous default on file |
| cb_person_cred_hist_length | Credit_history_length | int | 2 to 30 |

Also: 165 duplicate rows. Text values are normalised to capitalised form with underscores (for example "RENT" becomes "Rent").

## 3. Features used by the final model

Raw input (14 columns, `raw_X_*.csv`): Income, Home_ownership, Employment_length, Loan_intent, internal_credit_rating (A to G mapped to 7 to 1), Loan_amount, Interest_rate, Loan_percent_income, Default (Y/N mapped to True/False), Credit_history_length, plus four derived features:

| Derived feature | Definition | Built in |
|---|---|---|
| is_eligible | 18 <= Age <= 60 | 04 |
| age_employment_ratio | Employment_length / Age | 04 |
| income_per_credit_year | Income / Credit_history_length | 04 |
| age_group | 18-25, 26-35, 36-45, 46-60, 60+ | 05 |

`Age` itself is not a model column; it enters only through `is_eligible`, `age_employment_ratio` and `age_group`.

Encoded model input (28 columns, in this order): one-hot Home_ownership (4), Loan_intent (6), Default (2), is_eligible (2), age_group (5), then 9 numeric passthrough columns (Income, Employment_length, internal_credit_rating, Loan_amount, Interest_rate, Loan_percent_income, Credit_history_length, age_employment_ratio, income_per_credit_year).

## 4. Preprocessing, step by step

1. **Dedupe** (02): 32,581 to 32,416 rows.
2. **Split 1** (02): 80/20 stratified, `random_state=42`: 25,932 train and 6,484 held-out test.
3. **Missing values** (02, fit on train only, applied to test): Employment_length filled by group median over age bins (train mapping, train overall median as fallback); remaining numeric nulls by `StandardScaler` + `KNNImputer(5)` + inverse scaling.
4. **Data-entry fixes** (02): Age >= 100 replaced by the train IQR upper limit (40); Employment_length >= 100 replaced by the train IQR lower limit (0). Applied to both paths.
5. **Two data paths** from here:
   - *Capped path:* additionally clips Income and Loan_amount at the train 99th percentile and recomputes Loan_percent_income.
   - *Raw (no-cap) path:* no further capping. This is the path the final model uses.
6. **Feature engineering** (04): `is_eligible`, `age_employment_ratio`, `income_per_credit_year` on both paths.
7. **Transformation** (05): equal-frequency bins, WOE/IV analysis, a logistic regression on WOE features that produces a `credit_score` (300 to 900) and a `high_risk_flag` (Loan_percent_income > 0.4 and credit_score < 600); these two exist on the capped path only. Then `age_group`, the rating map, Default to boolean, and encoders.
8. **Split 2** (05): the 25,932 training rows are split 70/30 stratified, `random_state=32`: 18,152 fit rows and 7,780 validation rows.
9. **Encoders** (05, fit on the 18,152 fit rows):
   - `preprocessor.pkl`: capped path, scaler + PowerTransformer + one-hot, 29 features. Used only for the baseline comparison in 06.
   - `preprocessor_for_encoding.pkl`: raw path, one-hot + passthrough, 28 features. Used by the final model.

## 5. Model input and output

- **Input:** the 28-column encoded frame above (column names without pipeline prefixes).
- **Output:** `predict_proba(X)[:, 1]` = probability of default. Decision: probability >= **0.62** means predicted default (reject), otherwise approve.
- **Final XGBoost parameters:** n_estimators 100, max_depth 8, learning_rate 0.1, reg_lambda 1, scale_pos_weight 2.
- **Threshold:** chosen to minimise business cost on the validation split (error costs Rs. 378 per missed defaulter, Rs. 316 per wrongly rejected applicant).
- **Probabilities are not calibrated** (class weighting), so use them for ranking and approve/reject only.

| Model | Input format | Threshold | Validation cost (Rs.) | Test ROC-AUC | Test cost (Rs.) |
|---|---|---|---|---|---|
| XGBoost (selected) | encoded DataFrame (28 cols) | 0.62 | 186,340 | 0.9411 | 155,258 |
| CatBoost | raw DataFrame, categorical as strings | 0.55 | 190,832 | 0.9301 | 163,102 |
| Random Forest | encoded array (28 cols) | 0.62 | 197,842 | 0.9256 | 169,802 |

## 6. Saved artifacts and paths (relative to `project/`)

| Path | What it is | Status |
|---|---|---|
| `artifacts/models/final_model.pkl` | selected XGBoost model | current |
| `artifacts/models/final_model_metadata.json` | threshold, params, cost assumptions, validation and test metrics | current |
| `artifacts/models/preprocessor_for_encoding.pkl` | encoder for the final model (14 in, 28 out) | current |
| `artifacts/models/{xgb,catb,rf}_final_model.pkl` + `_metadata.json` | each tuned model with its own threshold and metrics | current |
| `artifacts/models/fairness_report.json` | age-group fairness result | current |
| `artifacts/splits/x_y_splits.npz` | encoded splits (train/validation/holdout) and labels | current |
| `artifacts/predictions/fair_prediction.npy` | final model's decisions on the held-out test set | current |
| `data/processed/raw_X_{train,test,holdout}.csv` | 14-column raw-path features (fit / validation / held-out) | current |
| `data/processed/scaled_raw_data_*.csv` | encoded versions for XGBoost | current |
| `reports/drift_report.json` | train vs test drift (real data) | current |
| `artifacts/models/preprocessor.pkl` | capped-path preprocessor | current but not used by the final model |
| `artifacts/models/metadata.json` | old Random Forest record (threshold 0.32) | stale |
| `artifacts/models/fairness_optimizer_NOT_ADOPTED.pkl` | old rejected fairness fix (60 MB) | stale |
| `artifacts/features/X_train.json`, `train_cat_features.json` | earlier outputs | stale |
| `data/processed/{df_eda, train_df_cleaned, test_df_cleaned, transformed_train_df, transformed_test_df, scaled_raw_data__copy_test_df}.csv` | earlier outputs, not rewritten by the current run | stale |

## 7. Notebook workflow

| # | Notebook | What it does | Reads | Writes |
|---|---|---|---|---|
| 01 | data_understanding | loads raw data, renames columns, checks ranges, normalises text | raw CSV | `df.csv` |
| 02 | data_preprocessing | dedupe, 80/20 split, null handling, outlier checks, data-entry fixes, capping | `df.csv` | `train_df.csv`, `test_df.csv`, `no_nan_*`, `capped_*`, `no_capped_*`, outlier files |
| 03 | eda | univariate and bivariate plots (visual only) | cleaned data | none needed |
| 04 | feature_engineering | `is_eligible`, ratios | `capped_*`, `no_capped_*` | `engineered_clean_*`, `engineered_raw_*` |
| 05 | feature_transformation | WOE/IV, credit score, age groups, rating map, 70/30 split, encoders; saves held-out test set | `engineered_*` | `raw_X_*`, `scaled_*`, preprocessors, `x_y_splits.npz`, feature JSONs |
| 06 | model_training | baselines, CatBoost/XGBoost/RF grid search, leakage check, cost-based thresholds on validation, model selection, final test evaluation, SHAP, saving | splits, `raw_X_*`, `scaled_raw_data_*` | model pkls, metadata, `final_model*`, `fair_prediction.npy` |
| 07 | fairness_check | age-group fairness on the test set; correction only if needed and helpful | `final_model.pkl`, test data | `fairness_report.json` |
| 08 | drift_detection | KS and chi-square tests with multiple-testing correction; injected-shift self-test | `train_df`, `test_df` | `drift_report.json` |

All eight live notebooks were executed with no error outputs. Their code matches the versions I fixed on Dec 5 except notebook 06 (`RUN_GRID_SEARCH = True`) and a few extra empty cells.

## 8. End-to-end data flow

```
raw CSV (32,581)
  -> 01 rename + normalise text -> df.csv
  -> 02 dedupe (32,416) -> 80/20 split -> train 25,932 | test (HELD OUT) 6,484
       -> impute (train-fit) -> data-entry fixes -> {capped path | raw path}
  -> 04 add is_eligible, age_employment_ratio, income_per_credit_year
  -> 05 add age_group, map rating, Default to bool
       -> split train 70/30 -> fit 18,152 | validation 7,780
       -> fit encoders on fit rows; transform fit / validation / held-out test
  -> 06 train 3 models on fit rows -> pick threshold per model on validation (min cost)
       -> pick model on validation cost -> score held-out test ONCE -> save final_model
  -> 07 fairness on held-out test    -> 08 drift train vs test
```

Intended serving path (not yet implemented): raw record, then cleaning and imputation, then the 4 derived features, then `preprocessor_for_encoding`, then `final_model`, then probability >= 0.62.

## 9. Gaps and uncertainties

**Blocks deployment**
1. The imputer, scaler, group-median table and the age/employment replacement values from notebook 02 are not saved, so null values cannot be filled at inference (9.6% of interest rates and 2.7% of employment lengths are missing in the raw data).
2. There is no single raw-to-prediction pipeline; the logic lives in notebook cells (`__init__.py` only imports libraries).
3. `income_per_credit_year` divides by `Credit_history_length` with no zero guard (the training data has min 2, so it never failed).
4. No `requirements.txt`; pickles depend on exact library versions. Your installed package versions were not read (the shell on your computer was unavailable); the files loaded and reproduced their metrics in my environment (Python 3.13, scikit-learn 1.9.1, xgboost 3.4.1), but I did not inspect any version warnings.

**Needs a business or legal decision**
5. The error costs (Rs. 378 / Rs. 316) are assumptions that drive the threshold and model choice.
6. Age-derived inputs (`age_group`, `is_eligible`, `age_employment_ratio`) may be a problem under lending regulations.

**Data and modelling questions**
7. Replacing Employment_length >= 100 with 0 and Age >= 100 with 40 follows the notebook's rule but is a judgment call (7 rows in total).
8. The capped path uses a `credit_score` from a logistic regression trained with the target (cross-validated on train), plus WOE maps; neither is saved. This only affects the capped path, which the final model does not use.
9. The 70/30 split calls `train_test_split` twice (clean and raw) and the second call overwrites `y_train`/`y_test`; it relies on identical row order and the same `random_state`, and uses `stratify=y` from the clean path for both. It works today but is fragile.
10. Notebook 02 computes `upper_limit_income_test` from the test set but only to count rows, not to cap; harmless but contradicts the stated train-only rule if anyone reuses it.
11. Final numbers changed between runs (AUC 0.9435 to 0.9411, threshold 0.63 to 0.62) because the full grid search re-ran on the data-entry-corrected raw path. Whether the grid search is fully seeded was not verified, so small run-to-run differences are possible.
12. Random Forest overfits (train/validation gap about 0.056); it is not the selected model.
13. The 60+ age group has only 16 test rows and is merged into 46-60 for fairness.

**Housekeeping**
14. A stray file `sdd` (8 KB, created 2026-12-06) sits in the project root; it is saved terminal output of a `git diff` showing the notebooks being moved from a `notebooks/` folder.
15. `.gitignore` names `/notebooks/catboost_info`, but the real folders are `multiple_stage_notebooks/catboost_info` and `reports/catboost_info`.
16. The README is a single line; there are no tests.
17. `git status` and the remote state were not checked this session.
18. Notebook 03 (EDA) was listed but not examined in depth; it does not affect any saved artifact.
