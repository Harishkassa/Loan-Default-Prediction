"""Fixed values in one place, copied from the notebooks and the saved model files."""
from typing import Literal, get_args

# --- Applicant input -------------------------------------------------------

HomeOwnership = Literal["Rent", "Mortgage", "Own", "Other"]
LoanIntent = Literal[
    "Debtconsolidation", "Education", "Homeimprovement", "Medical", "Personal", "Venture"
]
CreditRating = Literal["A", "B", "C", "D", "E", "F", "G"]
DefaultFlag = Literal["Y", "N"]

HOME_OWNERSHIP_VALUES = get_args(HomeOwnership)
LOAN_INTENT_VALUES = get_args(LoanIntent)
CREDIT_RATING_VALUES = get_args(CreditRating)

TARGET = "Loan_status"

INPUT_FIELDS = (
    "Age",
    "Income",
    "Home_ownership",
    "Employment_length",
    "Loan_intent",
    "internal_credit_rating",
    "Loan_amount",
    "Interest_rate",
    "Loan_percent_income",
    "Default",
    "Credit_history_length",
)

MAX_BATCH_SIZE = 1000

# Employment_length may be at most Age minus this. In the raw data every real row passes.
MIN_WORK_START_AGE = 15

# --- Raw data (notebooks 01, 02 and 05) ------------------------------------

RAW_COLUMN_NAMES = {
    "person_age": "Age",
    "person_income": "Income",
    "person_home_ownership": "Home_ownership",
    "person_emp_length": "Employment_length",
    "loan_intent": "Loan_intent",
    "loan_grade": "internal_credit_rating",
    "loan_amnt": "Loan_amount",
    "loan_int_rate": "Interest_rate",
    "loan_status": TARGET,
    "loan_percent_income": "Loan_percent_income",
    "cb_person_default_on_file": "Default",
    "cb_person_cred_hist_length": "Credit_history_length",
}

TEST_SIZE = 0.2
TEST_SEED = 42
VALIDATION_SIZE = 0.3
VALIDATION_SEED = 32

# --- Cleaning (notebook 02) ------------------------------------------------

# Age bins for the Employment_length group medians. Not the same as AGE_GROUP_BINS.
CLEANING_AGE_BINS = (0, 28, 40, 100)
CLEANING_AGE_LABELS = ("Young", "Middle", "Senior")
KNN_NEIGHBORS = 5

# The columns the KNN imputer sees, in order.
NUMERIC_COLUMNS = (
    "Age",
    "Income",
    "Employment_length",
    "Loan_amount",
    "Interest_rate",
    "Loan_percent_income",
    "Credit_history_length",
)
# The only columns that had blanks in training, so the only ones the Cleaner fills.
FILLABLE_COLUMNS = ("Employment_length", "Interest_rate")

# Age or Employment_length at or above this is a data-entry error.
ENTRY_ERROR_LIMIT = 100
AGE_FIX = 40
EMPLOYMENT_FIX = 0

# --- Features (notebooks 04 and 05) ----------------------------------------

ELIGIBLE_MIN_AGE = 18
ELIGIBLE_MAX_AGE = 60

AGE_GROUP_BINS = (0, 18, 25, 35, 45, 60, float("inf"))
# "<18" (which includes age 18) never occurred in training, so the encoder has no column for it.
AGE_GROUP_LABELS = ("<18", "18-25", "26-35", "36-45", "46-60", "60+")

RATING_MAP = {"A": 7, "B": 6, "C": 5, "D": 4, "E": 3, "F": 2, "G": 1}
DEFAULT_MAP = {"Y": True, "N": False}

# The 14 columns the encoder takes, in order.
FEATURE_COLUMNS = (
    "Income",
    "Home_ownership",
    "Employment_length",
    "Loan_intent",
    "internal_credit_rating",
    "Loan_amount",
    "Interest_rate",
    "Loan_percent_income",
    "Default",
    "Credit_history_length",
    "is_eligible",
    "age_employment_ratio",
    "income_per_credit_year",
    "age_group",
)

# How the encoder treats them: one-hot, or passed through unchanged.
CATEGORICAL_FEATURES = ("Home_ownership", "Loan_intent", "Default", "is_eligible", "age_group")
PASSTHROUGH_FEATURES = tuple(c for c in FEATURE_COLUMNS if c not in CATEGORICAL_FEATURES)

# The 28 columns the model takes, in order.
MODEL_COLUMNS = (
    "Home_ownership_Mortgage",
    "Home_ownership_Other",
    "Home_ownership_Own",
    "Home_ownership_Rent",
    "Loan_intent_Debtconsolidation",
    "Loan_intent_Education",
    "Loan_intent_Homeimprovement",
    "Loan_intent_Medical",
    "Loan_intent_Personal",
    "Loan_intent_Venture",
    "Default_False",
    "Default_True",
    "is_eligible_False",
    "is_eligible_True",
    "age_group_18-25",
    "age_group_26-35",
    "age_group_36-45",
    "age_group_46-60",
    "age_group_60+",
    "Income",
    "Employment_length",
    "internal_credit_rating",
    "Loan_amount",
    "Interest_rate",
    "Loan_percent_income",
    "Credit_history_length",
    "age_employment_ratio",
    "income_per_credit_year",
)
