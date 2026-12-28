"""Settings and the expected file layout. Nothing here depends on one particular dataset."""
from __future__ import annotations

from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
RULES_DIR = Path(__file__).resolve().parent / "rules"
STATIC_DIR = Path(__file__).resolve().parent / "static"
DEFAULT_OUTPUT_DIR = PROJECT_DIR / "output"
KEY_FILE = PROJECT_DIR / ".secret_key"
KEY_ENV_VAR = "CLINICAL_SECRET_KEY"

DATABASE_NAME = "clinical.duckdb"
REPORT_NAME = "report.json"
REJECTED_NAME = "rejected_rows.csv"

# Counts below this are refused, including zero.
MIN_COUNT = 10

# Ages are stored as "90" for anyone 90 or over, because very old patients are easy to recognise.
MAX_STORED_AGE = 90

# Each patient's dates move by 1 to this many days, forwards or backwards.
MAX_SHIFT_DAYS = 365

# Text results longer than this are raw signals (ECG traces), unique to one person.
MAX_TEXT_LENGTH = 200

# Spellings of "blank" seen in exported files.
BLANK_WORDS = {"", "null", "nan", "n/a"}

FILES = {
    "patients": [
        "Id", "BIRTHDATE", "DEATHDATE", "SSN", "DRIVERS", "PASSPORT", "PREFIX", "FIRST", "LAST",
        "SUFFIX", "MAIDEN", "MARITAL", "RACE", "ETHNICITY", "GENDER", "BIRTHPLACE", "ADDRESS",
        "CITY", "STATE", "COUNTY", "ZIP", "LAT", "LON", "HEALTHCARE_EXPENSES", "HEALTHCARE_COVERAGE",
    ],
    "conditions": ["START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"],
    "medications": [
        "START", "STOP", "PATIENT", "PAYER", "ENCOUNTER", "CODE", "DESCRIPTION", "BASE_COST",
        "PAYER_COVERAGE", "DISPENSES", "TOTALCOST", "REASONCODE", "REASONDESCRIPTION",
    ],
    "observations": ["DATE", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION", "VALUE", "UNITS", "TYPE"],
}
