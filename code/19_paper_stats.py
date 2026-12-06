"""Numbers quoted in the paper's sentences, one text file each, so no number in the prose is typed by hand.

Writes output/paper/stats/<name>.txt (the formatted value only); paper/paper.qmd inserts each with
\\stat{<name>}. Every value is read from an analysis output or a project input:
  data/policy/state_mandates.csv, output/tables/policy_traits.csv   requirement designs (Section 1)
  data/policy/co_grantee_schools.csv                               Colorado grantee schools (Table 1 notes)
  data/derived/fsa_school_panel.parquet                            FAFSA cycles covered (Section 2)
  code/config.py                                                   sample screens (Section 2)
  output/tables/first_stage_by_state.csv, reduced_form_by_state.csv  state estimates (Sections 1-3)
  output/tables/pooling_hyper.csv                                  pooling results (Section 4)
  output/tables/pooling_baggr_check.csv                            baggr cross-check (appendix; optional step 13)
Counts of states are written as words ("eleven"); `<name>-cap` is the same word capitalized, for the
start of a sentence. Percentage-point versions (`-pp`) are 100 x the coefficient rounded as in the tables.

Usage (from the repository root):
    uv run --locked python code/19_paper_stats.py
"""

import duckdb
import pandas as pd

from config import (DERIVED, OUTPUT, PAPER, ROOT, SENIOR_SHARE_MAX, STUDENT_TEACHER_MAX,
                    STUDENT_TEACHER_MIN)

TABLES = OUTPUT / "tables"
STATS = PAPER / "stats"
POLICY = ROOT / "data" / "policy"
WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
         "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty"]


def write(name, value):
    """Save one formatted value as output/paper/stats/<name>.txt (no trailing newline)."""
    (STATS / f"{name}.txt").write_text(str(value))


def write_count(name, n):
    """Save a count as a word, lower case and capitalized (`<name>-cap`), and as a numeral (`<name>-num`)."""
    write(name, WORDS[n])
    write(f"{name}-cap", WORDS[n].capitalize())
    write(f"{name}-num", n)


def pp(x, digits=3):
    """A coefficient rounded as in the tables (digits), in percentage points with one decimal."""
    return f"{100 * round(x, digits):.1f}"


def policy_stats():
    """Section 1 and Table 1 notes: how many states have each requirement design."""
    traits = pd.read_csv(TABLES / "policy_traits.csv")
    n_states = len(pd.read_csv(POLICY / "state_mandates.csv"))
    has_req = traits["completion_only"].notna()   # Maryland: support duty only, no student requirement
    write_count("n-mandate-states", n_states)
    write_count("n-later-states", n_states - 1)   # states after Louisiana, the first
    write_count("n-requirement-states", int(has_req.sum()))
    write_count("n-graduation-req", int((traits.loc[has_req, "completion_only"] == 0).sum()))
    for trait, name in [("alt_app", "n-alt-app"), ("lea_assist", "n-lea-assist"), ("staff_waiver", "n-staff-waive")]:
        write_count(name, int(traits[trait].eq(1).sum()))
    co = pd.read_csv(POLICY / "co_grantee_schools.csv")
    write("co-grantee-schools", len(co))
    write("co-grantee-districts", co["grantee"].nunique())


def data_stats():
    """Section 2: FAFSA cycles covered (cycle YYYY-(YYYY+1) is the class of YYYY) and the sample screens."""
    lo, hi = duckdb.sql(f"SELECT min(class_year), max(class_year) "
                        f"FROM read_parquet('{(DERIVED / 'fsa_school_panel.parquet').as_posix()}')").fetchone()
    write("fsa-first-cycle", f"{lo}-{lo + 1}")
    write("fsa-last-cycle", f"{hi}-{hi + 1}")
    write("senior-share-max", f"{100 * SENIOR_SHARE_MAX:.0f}")
    write("student-teacher-min", STUDENT_TEACHER_MIN)
    write("student-teacher-max", STUDENT_TEACHER_MAX)


def state_stats():
    """Sections 1-3: number of states with each outcome, and Louisiana's main estimates."""
    fs = pd.read_csv(TABLES / "first_stage_by_state.csv").query("spec == 'main'").set_index("state")
    rf = pd.read_csv(TABLES / "reduced_form_by_state.csv").query("spec == 'main'").set_index("state")
    write_count("n-states-fafsa", len(fs))
    write_count("n-states-college", len(rf))
    write_count("n-excluded-fafsa", len(pd.read_csv(POLICY / "state_mandates.csv")) - len(fs))
    b, dose = round(fs.loc["LA", "beta"], 3), round(fs.loc["LA", "mean_dose"], 2)   # as shown in Table 3
    write("la-fafsa-beta", f"{b:.3f}")
    write("la-fafsa-beta-pp", pp(b))
    write("la-mean-dose", f"{dose:.2f}")
    write("la-fafsa-avg-dose", f"{b * dose:.5f}".rstrip("0"))   # beta x mean dose, from the rounded values
    write("la-fafsa-avg-dose-pp", f"{100 * b * dose:.1f}")
    write("la-college-beta", f"{rf.loc['LA', 'beta']:.3f}")
    write("la-college-beta-pp", pp(rf.loc["LA", "beta"]))


def pooling_stats():
    """Section 4: pooled average, spread across states, sign of the covariate slopes, and a new state's
    prediction (step 12: common window, main priors; Tables 5-7)."""
    h = pd.read_csv(TABLES / "pooling_hyper.csv").query("input_spec == 'common_window' and prior == 'main'") \
        .set_index(["outcome", "model", "parameter"])["mean"].sort_index()
    for outcome, tag in [("fafsa_completion", "fafsa"), ("college_enrollment", "college")]:
        write(f"mu-{tag}-cov-pp", pp(h[(outcome, "covariate", "mu")]))
        write(f"new-state-{tag}-pp", pp(h[(outcome, "covariate", "new_state")]))
        for model, m in [("no_covariate", "nocov"), ("covariate", "cov")]:
            write(f"sigma-{tag}-{m}", f"{h[(outcome, model, 'sigma_beta')]:.3f}")
        deltas = h[outcome, "covariate"].filter(like="delta_")
        write_count(f"n-negative-delta-{tag}", int((deltas.round(3) < 0).sum()))


def baggr_stats():
    """Appendix: how closely baggr's MCMC fit (optional step 13) reproduces the exact pooling results: the largest
    absolute gap between the two posterior means, and how many parameters it compares. Skipped when the
    check has not been run (baggr not installed)."""
    path = TABLES / "pooling_baggr_check.csv"
    if not path.exists():
        print("  pooling_baggr_check.csv not found (step 13 skipped): no baggr statistics")
        return
    b = pd.read_csv(path)
    write("baggr-max-diff", f"{(b['exact_mean'] - b['baggr_mean']).abs().max():.4f}")
    write("baggr-n-params", len(b))
    write("baggr-n-match", int(b["match"].sum()))


def main():
    STATS.mkdir(parents=True, exist_ok=True)
    for old in STATS.glob("*.txt"):   # rewrite every file each run, so none is left from an earlier run
        old.unlink()
    policy_stats()
    data_stats()
    state_stats()
    pooling_stats()
    baggr_stats()
    files = sorted(STATS.glob("*.txt"))
    print(f"Wrote {len(files)} statistics to {STATS.relative_to(ROOT)}:")
    for f in files:
        print(f"  {f.stem}: {f.read_text()}")


if __name__ == "__main__":
    main()
