"""Shared project paths. Scripts in code/ import from here: `from config import RAW`."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # repository root (parent of code/)
RAW = ROOT / "data" / "raw"           # unchanged source files; never edited by scripts
DERIVED = ROOT / "data" / "derived"   # generated analysis tables (Parquet)
OUTPUT = ROOT / "output"              # generated tables, figures, and checks
PAPER = OUTPUT / "paper"              # what the paper reads: tables/*.tex, figures/*.pdf

# The 15 states with a FAFSA graduation requirement (two-letter postal codes),
# in order of mandate adoption. Tables, source sections, and docs use this order.
STUDY_STATES = ["LA", "IL", "AL", "MD", "TX", "CO", "CA", "IN", "NH",
                "NE", "OK", "NY", "NJ", "CT", "PA"]

# Full state names, for table rows and figure labels.
STATE_NAMES = {"LA": "Louisiana", "IL": "Illinois", "AL": "Alabama", "MD": "Maryland", "TX": "Texas",
               "CO": "Colorado", "CA": "California", "IN": "Indiana", "NH": "New Hampshire", "NE": "Nebraska",
               "OK": "Oklahoma", "NY": "New York", "NJ": "New Jersey", "CT": "Connecticut", "PA": "Pennsylvania"}

# State FIPS codes of the study states (for APIs keyed by FIPS).
STATE_FIPS = {"LA": 22, "IL": 17, "AL": 1, "MD": 24, "TX": 48, "CO": 8, "CA": 6, "IN": 18,
              "NH": 33, "NE": 31, "OK": 40, "NY": 36, "NJ": 34, "CT": 9, "PA": 42}

# Sample screens (step 5), shared so the paper reports the values the code applies.
SENIOR_SHARE_MAX = 0.75   # seniors / grades 9-12 above this, in a school offering grade 9: not a graduating class
STUDENT_TEACHER_MIN, STUDENT_TEACHER_MAX = 5, 100   # plausible students per FTE teacher

# Left out of every estimate (step 6 on): CO until its covered-vs-uncovered design is decided;
# MD has no FAFSA requirement (county boards must only encourage and assist; Md. Code Educ. § 7-212).
# Remove a state here to put it back.
EXCLUDE_STATES = {"CO", "MD"}
