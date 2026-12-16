# Loan Default Prediction: Reusable Components and Deployment Gaps

Inspection only. Nothing in the project was changed. DVC, MLflow, Hydra and FastAPI have not been started. Reusability below is judged from reading the function definitions and saved files; each function was not run in isolation (the saved model and encoder were run and reproduce the metadata).

## 1. Reusable components

### 1.1 Ready to use as they are (saved files)

| File | Use in deployment |
|---|---|
| `artifacts/models/final_model.pkl` | XGBoost model (28 input columns) |
| `artifacts/models/final_model_metadata.json` | threshold 0.62, parameters, cost assumptions, metrics |
| `artifacts/models/preprocessor_for_encoding.pkl` | one-hot + passthrough encoder (14 raw columns in, 28 out) |
| `artifacts/models/fairness_report.json`, `reports/drift_report.json` | audit records |

### 1.2 Reusable code (needs moving from notebooks into a Python module)

| Function / class | Notebook | Reuse notes |
|---|---|---|
| `save_model_with_metadata`, `saved_best_param_grid` | 06 | reusable as is |
| `calculate_business_cost`, `find_cost_optimal_threshold`, `threshold_free_and_cost_metrics`, `evaluate_probability_metrics`, `calculate_pr_auc` | 06 | evaluation and threshold selection; cost constants are notebook globals |
| `check_leakage`, `explain_rows_with_shap`, `get_top_risk_customers`, `rule_based_risk_flag` | 06 | checks and explanations |
| `catboost_grid_search`, `xgb_grid_search`, `rf_grid_search` | 06 | training; need small edits to take settings as arguments |
| `check_fairness_on_test`, `merge_small_groups`, `apply_fairness_correction` | 07 | fairness checks |
| `StatisticalDriftDetection` | 08 | ready-made drift monitoring class |
| `drop_duplicates`, `split_and_save`, `convert_binary_to_bool`, `detect_outliers_and_capping`, `get_outlier_df` | 02 | training-time data cleaning |
| `fill_with_group_median`, `preprocess_missing_values` | 02 | right logic, but the fitted tables must be returned and saved |
| `generate_binning_column`, `calculate_woe_iv`, `apply_binning_test` | 05 | capped path only; final model does not use it |

## 2. Deployment gaps

### 2.1 Blocks deployment

1. **Cleaning tools are not saved.** The per-age-group median table, the overall median fallback, the KNN imputer with its scaler, and the replacement values (Age >= 100 becomes 40, Employment_length >= 100 becomes 0) exist only inside notebook 02. A new customer's blank Interest_rate or Employment_length cannot be filled the same way as in training. Fix later: refit them on the same train data (no model retraining) and save as a `.pkl`.
2. **No single raw-to-prediction function.** The steps raw record, clean, add `is_eligible`, `age_employment_ratio`, `income_per_credit_year`, add `age_group`, map the rating (A to G becomes 7 to 1), convert Default to True/False, encode, predict, compare with 0.62 exist only as notebook cells.
3. **No input validation.** Nothing checks column names, allowed categories, value ranges, or a zero Credit_history_length (divide by zero in `income_per_credit_year`).
4. **No dependency pinning.** No `requirements.txt`; the project needs `pandas<3`, and pickles depend on the library versions that created them. Versions on your computer were not read.

### 2.2 By tool (not started)

| Tool | Missing |
|---|---|
| FastAPI | `src/` code, request and response format, `/predict` and `/health` endpoints, model loaded once at start-up |
| Hydra | threshold 0.62, costs 378 / 316, paths and seeds are hard-coded in notebook cells |
| DVC | `data/`, `artifacts/` and `reports/` are in `.gitignore` with no tracking; stale files need cleaning first |
| MLflow | metrics exist only as JSON files; no experiment tracking |
| Docker / CI | no Dockerfile, no tests, no automated checks |

### 2.3 Needs a business or legal decision

- Confirm the error costs (Rs. 378 per missed defaulter, Rs. 316 per wrongly rejected applicant); they set the threshold.
- Compliance check on age-based features (`age_group`, `is_eligible`, `age_employment_ratio`).
- Decide whether probabilities need calibration; the current score is for ranking and approve/reject only.

### 2.4 Housekeeping

- Stray file `sdd` in the project root (saved `git diff` output).
- `.gitignore` names `/notebooks/catboost_info`; the real folders are `multiple_stage_notebooks/catboost_info` and `reports/catboost_info`.
- One-line README.
- Stale files in `artifacts/` (`metadata.json`, `fairness_optimizer_NOT_ADOPTED.pkl`, `features/X_train.json`, `features/train_cat_features.json`). Check any `data/processed/` stale-file list against your folder before deleting.

## 3. Suggested order (when you say start)

1. Save the cleaning tools as a `.pkl` (gap 1).
2. Write one `predict(raw_record)` function with validation (gaps 2 and 3).
3. Pin dependencies (gap 4).
4. Then FastAPI, followed by Hydra, DVC and MLflow.
