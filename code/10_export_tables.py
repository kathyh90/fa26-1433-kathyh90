"""Formatted results tables (HTML) for the paper draft, from the step 6, 8, and 9 CSVs.

Tables 1A and 1B: summary statistics of the first-stage and reduced-form samples by state (step 9).
Table 2: first stage by state (step 6).
Table 3: reduced form by state, with the first stage on the same sample (step 8).
Table 4: graduate-denominator specification vs. the baseline, same schools, with the
         graduate-ratio dose test in the notes (step 8).
Table 5: dose moved off the COVID (2020, 2021) and 2024 classes vs. the baseline
         dose, with pre-trend tests (steps 6, 8, 11).
Table 6: graduation outcome (federal 4-year ACGR) on dose x post, with pre-trend tests
         and the EDFacts agreement check (step 17).
Tables 7A, 7B: heterogeneity by school trait, by state: theta (high- minus low-trait
         schools' dose x post effect) for FAFSA completion and college enrollment (step 15).
Tables 7C, 7D: the same theta after pooling (each state's shrunk theta_k), with the pooled
         average and a new state's prediction (step 16).
Tables 7E, 7F: theta per absolute unit of the trait, for traits measured the same way in
         every state (step 15).
Table 8: FAFSA completion in the first covered class (event-study e = 0, relative to
         e = -1) next to the headline beta, each also scaled by the mean dose (steps 6, 11).
Table 9: mandate design and waiver strictness by state (data/policy/state_mandates.csv),
         with the headline beta and e = 0 coefficient.
Appendix (robustness and sensitivity checks not already in Tables 2-6):
Table A1: event-study pre-trend p-values by state, outcome, denominator and test (step 11).
Tables A2A, A2B: pre-trend p-values for the low- and high-trait groups of the heterogeneity
         analysis (step 15).
Table A3: pooled mu and sigma_beta by input window, covariate model and prior set (steps 12, 18).
Table A4: joint policy-trait pooling model at the tight, main and loose slope priors (step 12).
Table A5: leave-one-state-out predictions vs. each state's estimate (steps 12, 18).

Coefficients show the standard error (clustered by school) below them in
parentheses; * p<0.10, ** p<0.05, *** p<0.01. The HTML uploads to Google Drive
as a Google Doc (Drive converts headings and tables to native formatting).

Writes output/tables/results_tables.html.

Usage (from the repository root):
    uv run --locked python code/10_export_tables.py
"""

import html

import numpy as np
import pandas as pd
from scipy import stats

from config import OUTPUT, ROOT, STUDY_STATES

TABLES = OUTPUT / "tables"
OUT = TABLES / "results_tables.html"
POLICY = ROOT / "data" / "policy" / "state_mandates.csv"
# Table 9 waiver tiers, strictest first (assigned by waiver_tier from the `waiver_by` text).
WAIVER_TIERS = ["Family or adult student only", "Superintendent (district or state)", "School or district staff",
                "Set by the district", "No diploma consequence", "No student requirement"]
# Table 9 labels for state_mandates.csv `lea_support` (district duty to help students file).
LEA_SUPPORT = {"assist": "Must assist students", "information": "Must provide information",
               "forms_only": "Opt-out forms only", "grant_funded": "Grant-funded support (grantees)",
               "not_stated": "None stated"}
STATE_NAMES = {"LA": "Louisiana", "IL": "Illinois", "AL": "Alabama", "MD": "Maryland", "TX": "Texas",
               "CO": "Colorado", "CA": "California", "IN": "Indiana", "NH": "New Hampshire", "NE": "Nebraska",
               "OK": "Oklahoma", "NY": "New York", "NJ": "New Jersey", "CT": "Connecticut", "PA": "Pennsylvania"}
# Table 1 rows: variable -> (label, show SD). Indicators show the mean only.
SUMMARY_ROWS = {
    "enroll_total": ("Total enrollment", True), "enroll_g12": ("Grade 12 enrollment", True),
    "share_white": ("Share White", True), "share_black": ("Share Black", True),
    "share_hispanic": ("Share Hispanic", True), "share_asian": ("Share Asian", True),
    "share_frl": ("Share free/reduced-price lunch", True), "charter": ("Charter", False),
    "city": ("City", False), "suburb": ("Suburb", False), "town": ("Town", False), "rural": ("Rural", False),
    "pre_fcr": ("FAFSA completion rate (dose classes)", True), "dose": ("Dose (1 − completion)", True),
    "enroll": ("College enrollment rate", True),
}
# Outcome definitions (codebook, state_outcomes `window`), for the Table 3 notes.
WINDOWS = {
    "la_fall_oct31": "enrolled by Oct. 31 of the fall after graduation",
    "il_12m_sep30": "first enrolled by Sep. 30 of the year after graduation",
    "al_fall_public_instate": "enrolled the fall after graduation at an Alabama public college",
    "md_within_1yr": "enrolled within one year of graduation (MHEC + NSC)",
    "tx_fall_texas": "enrolled the fall after graduation at a Texas public or private college",
    "ca_12m_any": "enrolled at any U.S. college within 12 months",
    "in_year_after": "enrolled at any NSC college in the year after graduation",
    "nh_year_after": "enrolled at a 2- or 4-year college within the year after graduation",
    "ne_year_after": "on-time graduates enrolled at any NSC college June 1-May 31 after graduation",
}
# Heterogeneity dimensions (step 15 TRAITS and EXTERNAL): label of the high group in the median version.
DIMENSIONS = {
    "poverty": "Free/reduced-price lunch share", "nbhd_poverty": "Neighborhood poverty (EDGE)",
    "hispanic": "Hispanic share", "el_share": "English-learner share", "size": "Enrollment",
    "rural": "Rural (vs. not)", "charter": "Charter (vs. not)", "counselors": "Counselors per 100 students",
    "dist_2yr": "Distance to nearest public 2-year college", "dist_4yr": "Distance to nearest public 4-year college",
}
# One unit of Z in the absolute version (15_heterogeneity.ABSOLUTE_UNITS), for Tables 7E/7F.
ABSOLUTE_UNIT_LABELS = {
    "hispanic": "10 pp", "el_share": "10 pp", "nbhd_poverty": "1x poverty line", "size": "500 students",
    "counselors": "0.1 per 100 students", "dist_2yr": "10 km", "dist_4yr": "10 km",
}
STYLE = ("<style>body{font-family:Arial;font-size:10pt} table{border-collapse:collapse;font-size:8pt} "
         "td,th{border:1px solid #999;padding:2px 5px;text-align:center} td:first-child{text-align:left}"
         " p.note{font-size:8pt}</style>")


def stars(p):
    """Significance stars for a p-value."""
    return "***" if p < 0.01 else "**" if p < 0.05 else "*" if p < 0.10 else ""


def coef(beta, se, p):
    """Coefficient with stars, and the standard error in parentheses on the next line."""
    return f"{beta:.3f}{stars(p)}<br>({se:.3f})"


def num(x, digits=2):
    """Number for a cell: thousands separator for counts, blank if missing."""
    if pd.isna(x):
        return ""
    return f"{x:,.0f}" if abs(x) >= 100 else f"{x:.{digits}f}"


def count(x):
    """A count (schools) as a whole number with a thousands separator."""
    return f"{int(x):,}"


def html_table(header, rows):
    """An HTML table from a header list and a list of row lists (cells may hold <br>)."""
    head = "".join(f"<th>{html.escape(h)}</th>" for h in header)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><tr>{head}</tr>{body}</table>"


def summary_table(file):
    """Table 1A/1B from a step-9 CSV: one column per state plus All; SD in
    parentheses under the mean."""
    t = pd.read_csv(TABLES / file)
    states = [s for s in STUDY_STATES if s in t.columns]
    get = lambda v, stat: t[(t["variable"] == v) & (t["stat"].fillna("") == stat)].iloc[0]
    rows = []
    for v, (label, sd) in SUMMARY_ROWS.items():
        m, s = get(v, "mean"), get(v, "sd")
        rows.append([label] + [num(m[c]) + (f"<br>({num(s[c])})" if sd and pd.notna(m[c]) else "")
                               for c in states + ["All"]])
    n = get("n_schools", "")
    rows.append(["Schools"] + [count(n[c]) for c in states + ["All"]])
    return html_table([""] + states + ["All"], rows)


def spec_cell(d, spec):
    """Coefficient cell for one spec of a state's rows (indexed by spec), blank if the spec did not run."""
    return coef(*d.loc[spec, ["beta", "se", "p"]]) if spec in d.index else ""


def first_stage_table():
    """Table 2: main, no-FRL, and common-window (pooling input) first stage by state, with sample descriptors."""
    fs = pd.read_csv(TABLES / "first_stage_by_state.csv")
    rows = []
    for st in [s for s in STUDY_STATES if s in set(fs["state"])]:
        d = fs[fs["state"] == st].set_index("spec")
        m = d.loc["main"]
        rows.append([STATE_NAMES[st], coef(m.beta, m.se, m.p), coef(*d.loc["no_frl", ["beta", "se", "p"]]),
                     spec_cell(d, "common_window"), num(m.mean_fcr_pre), num(m.mean_dose), count(m.n_schools), m.classes])
        if "deneault" in d.index:
            r = d.loc["deneault"]
            rows.append([f"{STATE_NAMES[st]} (Deneault screens)", "", coef(r.beta, r.se, r.p), "",
                         num(r.mean_fcr_pre), num(r.mean_dose), count(r.n_schools), r.classes])
    return html_table(["State", "Main", "No FRL", "Common window (pooling input)", "Pre-mandate completion", "Mean dose", "Schools", "Classes"], rows)


def reduced_form_table():
    """Table 3: reduced form (main, no-FRL), first stage on the same sample, ratio,
    and schools before and after requiring the outcome."""
    rf = pd.read_csv(TABLES / "reduced_form_by_state.csv")
    rows = []
    for st in [s for s in STUDY_STATES if s in set(rf["state"])]:
        d = rf[rf["state"] == st].set_index("spec")
        for spec in ["main", "deneault"]:
            if spec not in d.index:
                continue
            r = d.loc[spec]
            label = STATE_NAMES[st] if spec == "main" else \
                f"{STATE_NAMES[st]} (Deneault screens{', penroll' if r.outcome == 'penroll' else ''})"
            # Deneault's spec has no FRL control, so it sits in the no-FRL column (as in Table 2)
            main_cell, no_frl = ((coef(r.beta, r.se, r.p), coef(*d.loc["no_frl", ["beta", "se", "p"]]))
                                 if spec == "main" else ("", coef(r.beta, r.se, r.p)))
            rows.append([label, main_cell, no_frl, spec_cell(d, "common_window") if spec == "main" else "",
                         coef(r.fs_beta, r.fs_se, 1.0),  # no p in the CSV: no stars
                         f"{r.rf_fs_ratio:.2f}", num(r.mean_y_pre),
                         f"{r.schools_first_stage_sample:,} → {r.n_schools:,}", r.classes])
    table = html_table(["State", "Reduced form: main", "Reduced form: no FRL",
                        "Reduced form: common window (pooling input)", "First stage, same sample",
                        "RF / FS", "Pre-mandate enrollment", "Schools (FS → RF)", "Classes"], rows)
    used = [w for w in WINDOWS if w in set(rf["window"])]
    by_state = {w: rf.loc[rf["window"] == w, "state"].iloc[0] for w in used}
    defs = "; ".join(f"{STATE_NAMES[by_state[w]]}: {WINDOWS[w]}" for w in used)
    return table, defs


def grad_table():
    """Table 4: first stage, reduced form, and ratio with the CCD grade-12 (baseline)
    and graduate denominators, each on its reduced-form sample (same schools)."""
    rf = pd.read_csv(TABLES / "reduced_form_by_state.csv")
    rows = []
    for st in [s for s in STUDY_STATES if s in set(rf.loc[rf["spec"] == "grad_denom", "state"])]:
        b, g = (rf[(rf["state"] == st) & (rf["spec"] == k)].iloc[0] for k in ["main", "grad_denom"])
        rows.append([STATE_NAMES[st], coef(b.fs_beta, b.fs_se, 1.0), coef(g.fs_beta, g.fs_se, 1.0),
                     f"{b.mean_dose:.2f} / {g.mean_dose:.2f}", coef(b.beta, b.se, b.p), coef(g.beta, g.se, g.p),
                     f"{b.rf_fs_ratio:.2f}", f"{g.rf_fs_ratio:.2f}", count(g.n_schools), g.classes])
    return html_table(["State", "First stage: grade 12", "First stage: graduates", "Mean dose (grade 12 / graduates)",
                       "Reduced form: grade 12", "Reduced form: graduates", "RF / FS: grade 12", "RF / FS: graduates",
                       "Schools", "Classes"], rows)


def grad_fs_only_note():
    """Table 4 note: states with a graduate-denominator first stage (first_stage_grad_by_state.csv) but no
    reduced form yet, with that first stage next to the baseline (main) first stage."""
    g = pd.read_csv(TABLES / "first_stage_grad_by_state.csv").set_index("state")
    fs = pd.read_csv(TABLES / "first_stage_by_state.csv").query("spec == 'main'").set_index("state")
    rf = set(pd.read_csv(TABLES / "reduced_form_by_state.csv").query("spec == 'grad_denom'")["state"])
    only = [s for s in STUDY_STATES if s in g.index and s not in rf]
    if not only:
        return ""
    cells = "; ".join(f"{STATE_NAMES[s]} {g.loc[s, 'beta']:.3f} (SE {g.loc[s, 'se']:.3f}, {g.loc[s, 'n_schools']:,} schools) "
                      f"vs. {fs.loc[s, 'beta']:.3f} (SE {fs.loc[s, 'se']:.3f}, {fs.loc[s, 'n_schools']:,}) with grade 12"
                      for s in only)
    return (f"First stage only, no post-mandate outcome yet (graduates vs. grade-12 denominator, main specification; "
            f"first_stage_grad_by_state.csv): {cells}. ")


def grad_ratio_note():
    """Table 4 note: does the graduate count respond to the mandate by dose? States where the main
    specification with y = graduates ÷ grade-12 enrollment (step 8, graduate_ratio_dose_test.csv) has a
    coefficient significant at 5%, untrimmed or with schools whose ratio leaves 0.5-1.5 dropped."""
    t = pd.read_csv(TABLES / "graduate_ratio_dose_test.csv")
    sig = t[t["p"] < 0.05].sort_values("spec").drop_duplicates("state").set_index("state")
    states = [s for s in STUDY_STATES if s in sig.index]
    if not states:
        return ("The graduate count does not respond to the mandate by dose: graduates ÷ grade-12 enrollment on "
                "dose × post is insignificant at 5% in every state (output/tables/graduate_ratio_dose_test.csv).")
    cells = "; ".join(f"{STATE_NAMES[s]} {sig.loc[s, 'beta']:.3f} (SE {sig.loc[s, 'se']:.3f}"
                      f"{', trimmed' if sig.loc[s, 'spec'] == 'main_trimmed' else ''})" for s in states)
    signs = set(np.sign(sig.loc[states, "beta"]))
    direction = ("rose" if signs == {1} else "fell" if signs == {-1} else "changed")
    return ("Caveat: in some states the graduate count responds to the mandate. With graduates ÷ grade-12 enrollment "
            "as the outcome of the main specification, dose × post is significant at 5% in "
            f"{len(states)} of {t['state'].nunique()} states ({cells}; trimmed: schools whose ratio is ever outside "
            f"0.5-1.5 dropped; output/tables/graduate_ratio_dose_test.csv): graduates per senior {direction} in "
            "high-dose schools after the mandate, which moves their graduate-denominator completion rate "
            f"{'down' if direction == 'rose' else 'up' if direction == 'fell' else ''} for reasons other than filing. "
            "Part of it may be mean reversion, since the dose is built over the same grade-12 enrollment.")


def clean_dose_table():
    """Table 5: main vs. clean_dose (dose classes moved off 2020, 2021, 2024): first
    stage, reduced form, and the pre_no_dose pre-trend p-value for each outcome."""
    fs = pd.read_csv(TABLES / "first_stage_by_state.csv").set_index(["state", "spec"])
    rf = pd.read_csv(TABLES / "reduced_form_by_state.csv").set_index(["state", "spec"])
    pt = pd.read_csv(TABLES / "event_study_pretrends.csv").query("test == 'pre_no_dose'") \
        .set_index(["state", "spec", "outcome"])["p"]
    timing = pd.read_parquet(OUTPUT.parent / "data" / "derived" / "policy_timing.parquet").query("school_id.isna()") \
        .set_index("state")

    def p_cell(key):
        return f"{pt[key]:.3f}" if key in pt.index and pd.notna(pt[key]) else ""

    rows = []
    for st in [s for s in STUDY_STATES if (s, "clean_dose") in fs.index]:
        t = timing.loc[st]
        for spec, classes in [("main", (t.dose_class_1, t.dose_class_2)),
                              ("clean_dose", (t.dose_clean_class_1, t.dose_clean_class_2))]:
            f, r = fs.loc[(st, spec)], rf.loc[(st, spec)] if (st, spec) in rf.index else None
            rows.append([STATE_NAMES[st] if spec == "main" else "", f"{int(classes[0])}, {int(classes[1])}",
                         coef(f.beta, f.se, f.p), coef(r.beta, r.se, r.p) if r is not None else "",
                         p_cell((st, spec, "fcr")), p_cell((st, spec, "enroll")), count(f.n_schools)])
    return html_table(["State", "Dose classes", "First stage", "Reduced form", "Pre-trend p: completion",
                       "Pre-trend p: enrollment", "Schools (first stage)"], rows)


def graduation_table():
    """Table 6: dose x post on the federal 4-year ACGR (common window and Deneault's window),
    the pre-trend p-values (main sample, step 11's tests), and the EDFacts agreement check."""
    g = pd.read_csv(TABLES / "graduation_by_state.csv").set_index(["state", "spec"])
    pt = pd.read_csv(TABLES / "graduation_pretrends.csv").set_index(["state", "test"])["p"]
    ed = pd.read_csv(TABLES / "graduation_edfacts_check.csv").set_index("state")
    p_cell = lambda st, t: f"{pt[(st, t)]:.3f}" if (st, t) in pt.index and pd.notna(pt[(st, t)]) else ""
    rows = []
    for st in [s for s in STUDY_STATES if (s, "common_window") in g.index]:
        c, m = g.loc[(st, "common_window")], g.loc[(st, "main")] if (st, "main") in g.index else None
        rows.append([STATE_NAMES[st], coef(c.beta, c.se, c.p), coef(m.beta, m.se, m.p) if m is not None else "",
                     p_cell(st, "pre_all"), p_cell(st, "pre_no_dose"), num(c.mean_gradrate_pre), num(c.mean_dose),
                     f"{ed.loc[st, 'share_inside_range']:.2f}" if st in ed.index else "", count(c.n_schools), c.classes])
    return html_table(["State", "Common window", "Deneault window", "Pre-trend p: all pre", "Pre-trend p: no dose classes",
                       "Pre-mandate graduation rate", "Mean dose", "Share inside EDFacts range", "Schools", "Classes"], rows)


def heterogeneity_table(outcome, version="median"):
    """Table 7A/7B (median) or 7E/7F (absolute): theta by dimension (rows) and state (columns) for one
    outcome; the absolute version adds the unit of Z."""
    h = pd.read_csv(TABLES / "heterogeneity_by_state.csv").query("outcome == @outcome and version == @version")
    states = [s for s in STUDY_STATES if s in set(h["state"])]
    h = h.set_index(["dimension", "state"])
    unit = version == "absolute"
    rows = [[DIMENSIONS[d]] + ([ABSOLUTE_UNIT_LABELS[d]] if unit else [])
            + [coef(*h.loc[(d, st), ["theta", "theta_se", "theta_p"]]) if (d, st) in h.index else "" for st in states]
            for d in DIMENSIONS if d in h.index.get_level_values(0)]
    return html_table([""] + (["Per"] if unit else []) + states, rows)


def interval(r):
    """Posterior mean with its 95% interval on the next line."""
    return f"{r['mean']:.3f}<br>[{r['q025']:.3f}, {r['q975']:.3f}]"


def shrunk_table(outcome, version="median"):
    """Table 7C/7D: each state's shrunk theta_k (posterior mean [95%], step 16) by dimension and state,
    then the pooled average mu and the predictive for a new state."""
    s = pd.read_csv(TABLES / "pooling_heterogeneity_states.csv") \
        .query("outcome == @outcome and version == @version and term == 'theta'") \
        .rename(columns={"shrunk_mean": "mean", "shrunk_q025": "q025", "shrunk_q975": "q975"}) \
        .set_index(["dimension", "state"])
    h = pd.read_csv(TABLES / "pooling_heterogeneity.csv") \
        .query("outcome == @outcome and version == @version and term == 'theta'").set_index(["dimension", "parameter"])
    states = [st for st in STUDY_STATES if st in set(s.index.get_level_values(1))]
    rows = [[DIMENSIONS[d]] + [interval(s.loc[(d, st)]) if (d, st) in s.index else "" for st in states]
            + [interval(h.loc[(d, "mu")]), interval(h.loc[(d, "new_state")])]
            for d in DIMENSIONS if d in s.index.get_level_values(0)]
    return html_table([""] + states + ["Pooled average", "New state"], rows)


def event_coefs(spec="main", outcome="fcr"):
    """Event-study coefficients (step 11) indexed by (state, e), with a two-sided p-value from
    the t distribution with (schools - 1) df, the same critical value as step 11's CIs."""
    es = pd.read_csv(TABLES / "event_study_by_state.csv").query("spec == @spec and outcome == @outcome")
    es["p"] = 2 * stats.t.sf((es["beta"] / es["se"]).abs(), es["n_schools_total"] - 1)
    return es.set_index(["state", "e"])


def first_class_table():
    """Table 8: headline beta (main) and the event-study e = 0 and e = 1 coefficients for FAFSA
    completion, each per unit dose and times the state's mean dose, with the pre-trend p-value."""
    fs = pd.read_csv(TABLES / "first_stage_by_state.csv").query("spec == 'main'").set_index("state")
    es = event_coefs()
    pt = pd.read_csv(TABLES / "event_study_pretrends.csv") \
        .query("spec == 'main' and outcome == 'fcr' and test == 'pre_no_dose'").drop_duplicates("state") \
        .set_index("state")["p"]
    cell = lambda st, e: coef(*es.loc[(st, e), ["beta", "se", "p"]]) if (st, e) in es.index else ""
    rows = []
    for st in [s for s in STUDY_STATES if s in fs.index and (s, 0) in es.index]:
        f, e0, dose = fs.loc[st], es.loc[(st, 0)], fs.loc[st, "mean_dose"]
        rows.append([STATE_NAMES[st], int(e0.class_year), coef(f.beta, f.se, f.p), f"{100 * f.beta * dose:.1f}",
                     cell(st, 0), f"{100 * e0.beta * dose:.1f}", cell(st, 1), num(dose),
                     f"{pt[st]:.3f}" if pd.notna(pt.get(st)) else "", count(f.n_schools)])
    return html_table(["State", "First covered class", "Headline β", "Headline β × mean dose (pp)",
                       "e = 0", "e = 0 × mean dose (pp)", "e = 1", "Mean dose", "Pre-trend p (no dose classes)",
                       "Schools"], rows)


def waiver_tier(waiver_by, consequence="diploma_withheld"):
    """Who besides the student's family can waive the requirement for a student, from the `waiver_by` text
    and `graduation_consequence`: school or district staff (counselor, principal, teacher, designee;
    California's LEA files the opt-out form for a pupil it exempts), a superintendent (Alabama's district
    superintendent; Louisiana's state superintendent on an LEA petition), or no one (family or adult student
    only). A principal's good-faith attestation (IL, NH) awards the diploma without a waiver, so it is not one;
    other states that do not withhold the diploma (NY, PA) are 'No diploma consequence' (DECISIONS 2026-11-30).
    Colorado leaves the conditions to each district."""
    w = str(waiver_by).lower()
    if w in ("n/a", "nan", ""):
        return "No student requirement"
    if "local education provider" in w:
        return "Set by the district"
    w = ";".join(p for p in w.split(";") if "good-faith" not in p)   # drop the good-faith attestation clause
    if any(k in w for k in ("counselor", "principal", "teacher", "designee", "exempt")):
        return "School or district staff"
    if consequence == "none":
        return "No diploma consequence"
    return "Superintendent (district or state)" if "superintendent" in w else "Family or adult student only"


def waiver_table():
    """Table 9: every mandate state's design, waiver tier and district support duty, in adoption order
    (STUDY_STATES), with the headline beta and e = 0 coefficient where estimated."""
    pol = pd.read_csv(POLICY)
    pol["tier"] = pd.Categorical([waiver_tier(w, c) for w, c in zip(pol["waiver_by"], pol["graduation_consequence"])],
                                 WAIVER_TIERS, ordered=True)
    pol["order"] = pol["state"].map(STUDY_STATES.index)
    fs = pd.read_csv(TABLES / "first_stage_by_state.csv").query("spec == 'main'").set_index("state")
    es = event_coefs()
    rows = [[STATE_NAMES[r.state], r.tier, html.escape(str(r.waiver_by)),
             LEA_SUPPORT[r.lea_support] + (f"<br><small>{html.escape(r.lea_support_detail)}</small>"
                                           if isinstance(r.lea_support_detail, str) else ""),
             r.policy_type.replace("_", " "),
             r.graduation_consequence.replace("_good_faith", " (good-faith exception)").replace("_", " "),
             int(r.first_covered_class),
             coef(*fs.loc[r.state, ["beta", "se", "p"]]) if r.state in fs.index else "",
             coef(*es.loc[(r.state, 0), ["beta", "se", "p"]]) if (r.state, 0) in es.index else ""]
            for r in pol.sort_values("order").itertuples()]
    return html_table(["State", "Waiver tier", "Who can waive", "District support duty", "Policy type", "Diploma",
                       "First covered class",
                       "Headline β", "e = 0"], rows)


# ---- Appendix: robustness and sensitivity checks -------------------------------------------
# Pooled outcomes (steps 12 and 18) -> (column label, hyper CSV, leave-one-out CSV).
POOLED = {"fafsa_completion": ("FAFSA completion", "pooling_hyper.csv", "pooling_loo.csv"),
          "college_enrollment": ("College enrollment", "pooling_hyper.csv", "pooling_loo.csv"),
          "graduation": ("Graduation", "pooling_graduation_hyper.csv", "pooling_graduation_loo.csv")}
# Table A3 rows: (input spec, model, prior) -> label. First row is the headline.
POOL_FITS = {
    ("common_window", "no_covariate", "main"): "Common window, no covariates, main priors (headline)",
    ("common_window", "no_covariate", "flat_uniform"): "Common window, no covariates, flat μ, uniform σ",
    ("common_window", "no_covariate", "half_cauchy_05"): "Common window, no covariates, half-Cauchy σ",
    ("common_window", "covariate", "main"): "Common window, policy traits, main priors",
    ("common_window", "covariate", "flat_uniform"): "Common window, policy traits, flat μ, uniform σ",
    ("common_window", "covariate", "half_cauchy_05"): "Common window, policy traits, half-Cauchy σ",
    ("main", "no_covariate", "main"): "Deneault window, no covariates, main priors",
    ("main", "covariate", "main"): "Deneault window, policy traits, main priors",
}
# Table A4 rows: joint covariate model parameter -> label (pooling_covariates_joint.csv).
JOINT_PARAMS = {"mu": "μ (average fitted effect)", "completion_only": "Completion-only policy",
                "alt_app": "Alternative application", "lea_assist": "District must assist",
                "staff_waiver": "Staff can waive", "sigma_beta": "σ_β (spread across states)"}
SLOPE_PRIORS = ["tight", "main", "loose"]


def p_cell(p):
    """A p-value to three decimals, blank if missing (test not possible)."""
    return f"{p:.3f}" if pd.notna(p) else ""


def pretrend_table():
    """Table A1: event-study pre-trend p-values (step 11) by state, for each outcome, FAFSA
    denominator (main: CCD grade 12; grad_denom: graduates) and test (all pre / no dose classes)."""
    pt = pd.read_csv(TABLES / "event_study_pretrends.csv").set_index(["state", "outcome", "spec", "test"])["p"]
    cols = [(y, sp, t) for y in ["fcr", "enroll"] for sp in ["main", "grad_denom"] for t in ["pre_all", "pre_no_dose"]]
    label = {"fcr": "Completion", "enroll": "Enrollment", "main": "grade 12", "grad_denom": "graduates",
             "pre_all": "all pre", "pre_no_dose": "no dose classes"}
    states = [s for s in STUDY_STATES if s in set(pt.index.get_level_values(0))]
    rows = [[STATE_NAMES[st]] + [p_cell(pt.get((st, *c))) for c in cols] for st in states]
    return html_table(["State"] + [f"{label[y]}: {label[sp]}, {label[t]}" for y, sp, t in cols], rows)


def het_pretrend_table(outcome):
    """Table A2A/A2B: pre-trend p-value (pre_no_dose) of the event study run separately on the low- and
    high-trait schools (step 15, median version), as 'low / high', by trait (rows) and state (columns)."""
    h = pd.read_csv(TABLES / "heterogeneity_pretrends.csv").query("outcome == @outcome") \
        .set_index(["dimension", "state", "group"])["pre_no_dose_p"]
    states = [s for s in STUDY_STATES if s in set(h.index.get_level_values(1))]
    cell = lambda d, st: (f"{p_cell(h.get((d, st, 'low')))} / {p_cell(h.get((d, st, 'high')))}"
                          if h.reindex([(d, st, g) for g in ("low", "high")]).notna().any() else "")
    rows = [[DIMENSIONS[d]] + [cell(d, st) for st in states] for d in DIMENSIONS if d in h.index.get_level_values(0)]
    return html_table([""] + states, rows)


def pooling_sensitivity_table():
    """Table A3: pooled average (μ) and spread across states (σ_β) by outcome under each input window,
    model and prior set (steps 12 and 18); posterior mean with 95% interval."""
    hyper = pd.concat([pd.read_csv(TABLES / f) for f in dict.fromkeys(v[1] for v in POOLED.values())]) \
        .set_index(["input_spec", "model", "prior", "outcome", "parameter"])
    cell = lambda fit, o, par: interval(hyper.loc[(*fit, o, par)]) if (*fit, o, par) in hyper.index else ""
    rows = [[label] + [cell(fit, o, par) for o in POOLED for par in ["mu", "sigma_beta"]]
            for fit, label in POOL_FITS.items()]
    return html_table(["Input window, model, priors"] + [f"{POOLED[o][0]}: {s}" for o in POOLED for s in ["μ", "σ_β"]],
                      rows)


def slope_prior_table():
    """Table A4: the joint policy-trait model (step 12) at the tight, main and loose ridge priors on
    the slopes, by outcome; posterior mean with 95% interval."""
    j = pd.read_csv(TABLES / "pooling_covariates_joint.csv").set_index(["outcome", "slope_prior", "parameter"]).sort_index()
    outcomes = [o for o in POOLED if o in set(j.index.get_level_values(0))]
    rows = [[label] + [interval(j.loc[(o, sp, par)]) if (o, sp, par) in j.index else "" for o in outcomes for sp in SLOPE_PRIORS]
            for par, label in JOINT_PARAMS.items()]
    sds = {(o, sp): j.loc[(o, sp), "slope_sd"].iloc[0] for o in outcomes for sp in SLOPE_PRIORS}
    return html_table([""] + [f"{POOLED[o][0]}: {sp} (SD {sds[(o, sp)]:g})" for o in outcomes for sp in SLOPE_PRIORS], rows)


def loo_table():
    """Table A5: leave-one-state-out check (steps 12 and 18): each state's estimate next to the posterior
    predictive for it from the other states (no covariates, main priors, common window); † = the
    estimate is outside the 95% predictive interval."""
    loo = pd.concat([pd.read_csv(TABLES / f) for f in dict.fromkeys(v[2] for v in POOLED.values())]) \
        .query("input_spec == 'common_window'").set_index(["outcome", "dropped"])
    pred = lambda r: (f"{r.pred_mean:.3f}{'' if r.inside_95 else '†'}<br>[{r.pred_q025:.3f}, {r.pred_q975:.3f}]")
    rows = [[STATE_NAMES[st]] + [c for o in POOLED for c in
                                 ((f"{loo.loc[(o, st)].beta:.3f}<br>({loo.loc[(o, st)].se:.3f})", pred(loo.loc[(o, st)]))
                                  if (o, st) in loo.index else ("", ""))]
            for st in STUDY_STATES if st in set(loo.index.get_level_values(1))]
    n_out = {o: int((~loo.loc[o, "inside_95"].astype(bool)).sum()) for o in POOLED}
    header = ["State"] + [f"{POOLED[o][0]}: {k}" for o in POOLED for k in ["estimate", "predicted"]]
    return html_table(header, rows), n_out


def main():
    rf_table, defs = reduced_form_table()
    loo, n_out = loo_table()
    rf = pd.read_csv(TABLES / "reduced_form_by_state.csv").query("spec == 'main'")
    drops = "; ".join(f"{STATE_NAMES[r.state]} {r.dropped_no_outcome} with no outcome, "
                      f"{r.dropped_partial_outcome} missing some classes"
                      for r in rf.itertuples() if r.dropped_no_outcome + r.dropped_partial_outcome)
    # First-stage states without a reduced form: no post-mandate outcome yet
    missing = [STATE_NAMES[s] for s in STUDY_STATES
               if s in set(pd.read_csv(TABLES / "first_stage_by_state.csv")["state"]) - set(rf["state"])]
    names = " and ".join([", ".join(missing[:-1]), missing[-1]] if len(missing) > 1 else missing)
    no_post = (f"{names} {'have' if len(missing) > 1 else 'has'} no post-mandate outcome yet; " if missing
               else "Every first-stage state has a post-mandate outcome; ")
    parts = [
        "<h1>Results tables</h1>",
        "<h2>Table 1A. Characteristics of sample high schools, by state: first-stage sample</h2>",
        summary_table("summary_stats_fs_by_state.csv"),
        "<h2>Table 1B. Characteristics of sample high schools, by state: reduced-form sample</h2>",
        summary_table("summary_stats_rf_by_state.csv"),
        "<p class='note'>Notes: Public high schools in each state's main-specification sample: Table 1A the "
        "first-stage sample (Table 2), Table 1B the reduced-form sample (Table 3: window classes with outcome data, "
        "schools with the outcome in all of them). Each school is averaged over its pre-mandate sample classes; "
        "cells are unweighted means across schools, standard deviations in parentheses (indicators show means only). "
        "Shares describe the average school, not the state's students. In Table 1A the college enrollment rate is "
        "averaged over the schools and classes that have it. Locale from the NCES locale code. Charter is blank where "
        "CCD reports no charter status. Sources: CCD, FSA FAFSA completion files, state college-going reports.</p>",
        "<h2>Table 2. First stage: FAFSA completion on dose × post, by state</h2>", first_stage_table(),
        "<p class='note'>Notes: Each cell is the coefficient on dose × post from a separate regression of the FAFSA "
        "completion rate (completions ÷ CCD grade-12 enrollment, capped at 1) with school and class fixed effects, "
        "weighted by pre-mandate students per grade; standard errors clustered by school in parentheses. Controls: "
        "race shares, enrollment and its square, and (main) the free/reduced-price lunch share; Illinois's main "
        "specification omits it because CCD has no FRL data for its first covered class. Dose = 1 − mean completion "
        "in the two dose classes. Sample: regular and career/technical public high schools, never virtual, "
        "with no window class in which seniors exceed 75% of grades 9-12 (main and no FRL); the Deneault-screens rows drop only special-education schools, keeping alternative "
        "and virtual schools, with the no-FRL controls. Colorado and Maryland (no FAFSA requirement) are excluded. Main and no FRL use Deneault's window "
        "(e = -4 to +1 where available); the common window (e = -3 to 0 in every state, main controls) is the input to "
        "the pooling, so its estimates match the pooling report's own estimates. Preliminary: grade-12 enrollment denominator. "
        "* p&lt;0.10, ** p&lt;0.05, *** p&lt;0.01.</p>",
        "<h2>Table 3. Reduced form: college enrollment on dose × post, by state</h2>", rf_table,
        "<p class='note'>Notes: As Table 2, with the state's college enrollment rate (share of graduates) as the "
        "outcome, on the first-stage sample limited to window classes with outcome data and schools with the "
        "outcome in every one of them. The first stage is re-estimated on the same sample (main specification; standard "
        "error only, no stars), and RF / FS is the ratio of the two coefficients (no standard error); both use the main "
        "specification. The common-window column is the reduced form over e = -3 to 0, the input to the pooling. "
        f"{no_post}Connecticut and Pennsylvania outcomes are not built; Colorado and Maryland are excluded. "
        f"Outcomes differ by state, so coefficients compare within a state, not across states: {defs}. "
        f"Schools dropped by the outcome requirement (main): {drops}. "
        "* p&lt;0.10, ** p&lt;0.05, *** p&lt;0.01.</p>",
        "<h2>Table 4. Graduate denominator: FAFSA completion per graduate instead of per grade-12 student</h2>",
        grad_table(),
        "<p class='note'>Notes: Main specification of Tables 2 and 3 on each state's reduced-form sample, with FAFSA "
        "completion (and so dose) measured two ways: completions ÷ CCD grade-12 enrollment (fall of senior year; "
        "baseline) and completions ÷ the state's graduate count of the class, the same count as the college "
        "enrollment rate's denominator (capped at 1). Both columns use the same schools and classes. The reduced-form "
        "outcome is the same; its coefficient changes only through dose. New Jersey's and New York's graduate counts are "
        "4-year cohort graduates from their graduation-rate files. Illinois publishes no school graduate counts and "
        f"Oklahoma has none for the post-mandate classes. {grad_fs_only_note()}Graduate counts have no breaks "
        "within a state over the window: graduates ÷ grade-12 enrollment is stable by class (output/tables/graduate_denominator_check.csv). "
        f"{grad_ratio_note()} "
        "First-stage cells show standard errors only. * p&lt;0.10, ** p&lt;0.05, *** p&lt;0.01.</p>",
        "<h2>Table 5. Dose moved off the COVID and 2024 classes</h2>", clean_dose_table(),
        "<p class='note'>Notes: Main specification of Tables 2 and 3 with the baseline dose (first row: the two "
        "classes before the reference class) and with the dose from the two newest classes before the reference "
        "class that are not 2020, 2021 (COVID) or 2024 (FAFSA rollout) (second row). Only states whose dose classes "
        "this moves are shown; in Illinois (reference 2020) and the 2025 adopters (reference 2024) the flagged class "
        "is the reference class, not a dose class. Pre-trend p: event-study Wald test that all pre-period "
        "coefficients except the dose classes and the reference class are 0 (output/tables/event_study_pretrends.csv, "
        "pre_no_dose); blank where none can be tested. * p&lt;0.10, ** p&lt;0.05, *** p&lt;0.01.</p>",
        "<h2>Table 6. Graduation: 4-year graduation rate on dose × post, by state</h2>", graduation_table(),
        "<p class='note'>Notes: As Table 3, with the school's federal 4-year adjusted cohort graduation rate (ACGR, "
        "0-1) from the state's own file as the outcome; standard errors clustered by school in parentheses (the federal rate where a state also publishes a state rate; "
        "regular diplomas only; New York's total cohort as of August; New Jersey's School Performance Reports). "
        "Common window: e = -3 to 0 (the pooling input); Deneault window: e = -4 to +1 where available. Pre-trend p: "
        "event-study Wald tests on the Deneault-window schools that all pre-period coefficients are 0 (all pre) or all "
        "except the dose classes (no dose classes; blank where only dose classes are pre-period). Share inside EDFacts "
        "range: share of the state's exact school rates within the EDFacts range for the same school and class "
        "(± 0.5 for rounding; output/tables/graduation_edfacts_check.csv). Oklahoma publishes no school ACGR for its "
        "window. The enrollment denominator (graduate counts) is unchanged. * p&lt;0.10, ** p&lt;0.05, *** p&lt;0.01.</p>",
        "<h2>Table 7A. Heterogeneity by school trait: FAFSA completion</h2>", heterogeneity_table("fcr"),
        "<h2>Table 7B. Heterogeneity by school trait: college enrollment</h2>", heterogeneity_table("enroll"),
        "<p class='note'>Notes: Each cell is θ, the coefficient on dose × post × Z, from a separate regression per "
        "state, outcome and trait that adds class × Z fixed effects to the common-window (e = -3 to 0) specification "
        "of Tables 2 and 3 (standard errors clustered by school in parentheses): how much larger the dose × post effect is in schools above the state's median of the trait "
        "(rural and charter: the indicator) than in schools below it, at the same dose. Traits are school means over the "
        "pre-mandate sample classes. Pooled across states in output/pooling_summary.html (section 12); the per-SD "
        "version and the group pre-trend tests are in output/tables/heterogeneity_by_state.csv and "
        "heterogeneity_pretrends.csv. Caveat: the dose classes make up part of the window, so traits correlated with "
        "noisy completion rates (small schools) can show a θ from mean reversion. Blank: the state has no variation in "
        "the trait or no trait data. * p&lt;0.10, ** p&lt;0.05, *** p&lt;0.01.</p>",
        "<h2>Table 7C. Heterogeneity after pooling: FAFSA completion</h2>", shrunk_table("fcr"),
        "<h2>Table 7D. Heterogeneity after pooling: college enrollment</h2>", shrunk_table("enroll"),
        "<p class='note'>Notes: Each state cell is the state's θ from Tables 7A and 7B after Bayesian hierarchical "
        "pooling across states (Meager 2019, Sec. V.A; main priors, no state covariates): posterior mean with its 95% "
        "interval below. A state whose own θ is noisy is pulled toward the pooled average; a precise state keeps close "
        "to its own estimate (output/tables/pooling_heterogeneity_states.csv, with each state's weight on the average, "
        "ω). Pooled average: μ_θ, the average θ across the states. New state: the posterior predictive of θ for a "
        "state outside the sample, which adds the spread across states to the uncertainty about μ_θ. Blank: no θ "
        "for that state (Tables 7A and 7B).</p>",
        "<h2>Table 7E. Heterogeneity per absolute unit of the trait: FAFSA completion</h2>", heterogeneity_table("fcr", "absolute"),
        "<h2>Table 7F. Heterogeneity per absolute unit of the trait: college enrollment</h2>", heterogeneity_table("enroll", "absolute"),
        "<p class='note'>Notes: As Tables 7A and 7B, with Z in the same units in every state: θ is how much larger "
        "the dose × post effect is per unit shown in the Per column (pp: percentage points of students; 1x poverty "
        "line: neighborhood income one poverty line lower). Z is winsorized at the state's 1st and 99th percentiles "
        "and centered on the median school across all states. Only traits measured the same way in every state "
        "(federal files or CCD shares); the free/reduced-price lunch share is not comparable across states and is "
        "left out. θ assumes the gradient is linear across each state's range of the trait. Pooled in "
        "output/pooling_summary.html (section 12). * p&lt;0.10, ** p&lt;0.05, *** p&lt;0.01.</p>",
        "<h2>Table 8. FAFSA completion in the first covered class (event study) vs. the headline estimate</h2>",
        first_class_table(),
        "<p class='note'>Notes: Headline β: Table 2's main coefficient on dose × post. e = 0 and e = 1: the "
        "event-study coefficients on dose × the first and second covered classes, relative to the last pre-mandate "
        "class (e = -1, omitted), from the same sample, controls, weights and fixed effects "
        "(output/tables/event_study_by_state.csv); p-values from the t distribution with (schools − 1) df. "
        "Each coefficient is the gain in completion per unit of dose, i.e. for a school with no pre-mandate completions "
        "relative to one at 100%; × mean dose (percentage points) is that gain for a school at the state's mean dose. "
        "Both readings assume parallel trends and that schools at zero dose gained nothing. The headline β compares "
        "the post classes with the average of all window pre classes, including the two dose classes, in which "
        "high-dose schools dipped (mean reversion from building the dose from those classes); e = 0 compares with e = -1 "
        "only, which is not a dose class, so it avoids most of that bias but depends on e = -1 being a typical class "
        "(Illinois 2020 and Alabama and Texas 2021 are COVID classes; the 2025 adopters' e = -1 is 2024, the FAFSA "
        "rollout). Pre-trend p: Table 5's test on the pre classes other than the dose and reference classes "
        "(blank: none to test). * p&lt;0.10, ** p&lt;0.05, *** p&lt;0.01.</p>",
        "<h2>Table 9. Mandate design and waiver strictness, by state</h2>", waiver_table(),
        "<p class='note'>Notes: Policy fields from data/policy/state_mandates.csv (statute or regulation in its "
        "citation column). Waiver tier: who besides the student's family (parent, guardian, or an adult or "
        "emancipated student) can waive the requirement where the diploma is at stake, from strictest to loosest: no one; a superintendent (Alabama: the district "
        "superintendent; Louisiana: the state superintendent on an LEA's petition); or school or district staff (counselor, "
        "principal, teacher, or designee; conditions in 'Who can waive'); Colorado leaves waiver conditions to each district. "
        "Illinois's and New Hampshire's principal can attest a good-faith effort to help, and the diploma is then awarded; "
        "this exception is not a waiver, so both are family-only. California does not withhold the diploma, but its district "
        "must exempt a pupil unable to complete and file the opt-out form for them, so it is counted as school or district staff; "
        "New York and Pennsylvania do not withhold the diploma and have no staff route; Maryland has no student requirement. District support duty: what the mandate (or its rules) requires districts "
        "or schools to do to help students file, from EdTrust (2025) state profiles (state_mandates.csv lea_support; "
        "page in lea_support_source): must assist students (help completing the form, outreach); must provide "
        "information only, or direct students to assistance; opt-out forms only; grant-funded support at grantee "
        "schools; none stated (EdTrust describes no district duty for the covered classes). California and New Hampshire "
        "checked against the statute text; other states from EdTrust. Estimates as in Table 8; "
        "blank for Colorado and Maryland (excluded) and Connecticut and Pennsylvania (first covered class 2027). "
        "With 11 estimated states, the comparison is descriptive. * p&lt;0.10, ** p&lt;0.05, *** p&lt;0.01.</p>",
        "<h1>Appendix: robustness and sensitivity checks</h1>",
        "<p class='note'>Window (Deneault vs. common), the no-FRL controls and Deneault's sample screens are in "
        "Tables 2 and 3; the graduate denominator in Table 4; the dose moved off the COVID and 2024 classes in "
        "Table 5; the graduation outcome and its pre-trends in Table 6.</p>",
        "<h2>Table A1. Event-study pre-trend tests, by state</h2>", pretrend_table(),
        "<p class='note'>Notes: p-values of school-clustered Wald F tests from the event studies of Table 8, run on "
        "each state's main first-stage schools over all their classes (output/tables/event_study_pretrends.csv). "
        "All pre: every pre-period coefficient (e ≤ −2) is 0. No dose classes: the same without the dose classes "
        "(e = −3, −2), whose completion coefficients are mechanically negative because the dose is built from "
        "completion in those classes; this is the parallel-trends test for the first stage. Grade 12: FAFSA "
        "completion per CCD grade-12 student (main); graduates: per graduate, with the dose recomputed from it "
        "(Table 4's sample). Blank: no pre-period class to test, or no graduate counts (Illinois; "
        "Oklahoma after the mandate). The clean-dose tests are in Table 5.</p>",
        "<h2>Table A2A. Pre-trend tests by trait group: FAFSA completion</h2>", het_pretrend_table("fcr"),
        "<h2>Table A2B. Pre-trend tests by trait group: college enrollment</h2>", het_pretrend_table("enroll"),
        "<p class='note'>Notes: Each cell is 'low / high': the no-dose-classes pre-trend p-value (Table A1) of the "
        "event study run separately on schools below and above the state's median of the trait (rural, charter: "
        "the indicator), for the heterogeneity estimates of Tables 7A-7F "
        "(output/tables/heterogeneity_pretrends.csv). A trait's θ is credible only if both groups pass. Blank: "
        "no class other than the dose and reference classes to test (Louisiana), or no variation in the trait.</p>",
        "<h2>Table A3. Pooling: sensitivity to the input window, state covariates and priors</h2>",
        pooling_sensitivity_table(),
        "<p class='note'>Notes: Bayesian hierarchical pooling of the state estimates (Meager 2019; "
        "output/pooling_summary.html): posterior mean of the pooled average effect μ and of the spread of true "
        "state effects σ_β, 95% interval below. Common window: Tables 2, 3 and 6's common-window estimates "
        "(e = −3 to 0 in every state); Deneault window: their main estimates (e = −4 to +1 where available). "
        "Policy traits: completion-only policy, alternative application, district must assist and staff can waive "
        "(Table A4), centered, with the main ridge prior on the slopes; for graduation, the completion-only "
        "indicator alone. Main priors: μ ~ N(0, s²), σ_β ~ Half-Normal(0, 0.5s); flat μ with σ_β ~ Uniform(0, 1) "
        "(BDA3 default); half-Cauchy: σ_β ~ half-Cauchy(0, 0.05), which favors similar states. s = 1 for FAFSA "
        "completion and 0.5 for college enrollment and graduation.</p>",
        "<h2>Table A4. Pooling with policy traits: sensitivity to the slope prior</h2>", slope_prior_table(),
        "<p class='note'>Notes: The policy-trait model of Table A3 (common window, main priors on μ and σ_β) with "
        "each slope given a ridge prior N(0, SD²) of the SD shown: tight, main, or loose. A slope is the difference "
        "in the state effect where the trait = 1, holding the other traits fixed: a cross-state association across "
        "9-11 states, not a causal effect (output/tables/pooling_covariates_joint.csv). A slope that moves with "
        "the prior is mostly the prior.</p>",
        "<h2>Table A5. Pooling: leave-one-state-out predictions</h2>", loo,
        "<p class='note'>Notes: For each state, the pooling (common window, no covariates, main priors) is "
        "refit without it, and the posterior predictive for a new state (mean, 95% interval below) is compared "
        "with the state's own estimate (standard error in parentheses). † marks an estimate outside its predictive "
        f"interval (FAFSA completion: {n_out['fafsa_completion']}, college enrollment: "
        f"{n_out['college_enrollment']}, graduation: {n_out['graduation']} states). The predictive covers a state "
        "the other states describe well; † marks one they do not "
        "(output/tables/pooling_loo.csv, pooling_graduation_loo.csv).</p>",
    ]
    OUT.write_text(f"<html><head><meta charset='utf-8'>{STYLE}</head><body>{''.join(parts)}</body></html>",
                   encoding="utf-8")
    print(f"Wrote {OUT.relative_to(OUTPUT.parent)}")


if __name__ == "__main__":
    main()
