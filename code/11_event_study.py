"""Event study by state: dose x event-time effects and pre-trend tests.

Deneault's dosage DiD replaces the single D_s x Post_t with one interaction per
class (project-design.md, "Event study"). For each state and outcome y:

    y_it = sum_{k != -1} beta_k * dose_i * 1[e_it = k] + controls_it + school_i + class_t + error,

with the main specification's controls, weights, and school-clustered SEs (steps
6 and 8). e = -1 (the reference class) is omitted, so beta_k is the gap in y
between a school with dose 1 and one with dose 0 in class k, relative to that gap
in the reference class. Under parallel trends, beta_k = 0 for every k < -1.

Sample: the schools in the state's main first-stage sample (steps 6/8,
`state_sample`), over **all** their classes with the outcome and complete
controls, not just the estimation window (project-design.md: "The event study
uses all available years"), so the panel is unbalanced outside the window;
n_schools per class is reported. Partial-rollout and post-repeal classes
(Louisiana after 2024) are left out. y = fcr (first stage) or enroll (reduced
form). States whose outcome has no class other than e = -1 are skipped; states
with no post-period outcome yet (OK, NY, NJ enrollment) get pre-period
coefficients only.

Specifications (`spec`):
  main         FAFSA completion = completions / CCD grade-12 enrollment (step 5)
  grad_denom   completions / the state's graduate count, with dose recomputed from
               it (step 8 `with_graduate_denominator`), on the schools of step 8's
               graduate-denominator sample (`grad_sample`). Classes without a
               graduate count drop out (TX before e = -3, NJ before e = -5); IL has
               no counts and OK none after the mandate, so their samples are empty;
               NY uses 4-year cohort graduates (step 8 COHORT_DENOM_STATES). Same
               controls, weights, and enrollment outcome as main.
  clean_dose   as main with dose_clean (dose classes moved off 2020, 2021, 2024;
               step 6), in AL, TX, CA, IN, NH only.

Pre-trend tests (school-clustered Wald F, df = (q, clusters - 1)):
  pre_all       beta_k = 0 for all k <= -2
  pre_no_dose   beta_k = 0 for all k <= -2 except the dose classes (main and
                grad_denom: e = -3, -2, so k <= -4; clean_dose: its own dose classes).
                For y = fcr, beta_-3 and beta_-2 are mechanically negative: dose is
                1 - mean fcr in those classes, so noise in them reverts by e = -1.
                pre_no_dose is the clean parallel-trends test for the first stage.

Writes output/tables/event_study_by_state.csv (one row per state, outcome, and
class), output/tables/event_study_pretrends.csv (one row per state, outcome, and
test), output/tables/deneault_replication.csv (Louisiana, step by step toward Deneault 2023:
pooled and 2018/2019 effects; `deneault_replication`), and each figure as PDF in output/paper/figures
(for the paper) and PNG in output/figures: event_study_{fcr,enroll}
(main and grad_denom overlaid), event_study_{fcr,enroll}_main (main alone; the paper's Figures 1
and 2), event_study_la_in (Louisiana and Indiana, main, both outcomes), and
event_study_{fcr,enroll}_clean_dose (clean_dose alone, with its dose classes shaded, in the states
where it runs). Figures carry no title: the paper source gives the title and the notes (95% CIs;
grey band: dose classes; dotted line: first covered class).

Usage (from the repository root):
    uv run --locked python code/11_event_study.py
"""

import importlib.util

import matplotlib
import numpy as np
import pandas as pd
import pyfixest as pf
from scipy import stats

from config import OUTPUT, PAPER, ROOT, STATE_NAMES, STUDY_STATES

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

OUT_COEF = OUTPUT / "tables" / "event_study_by_state.csv"
OUT_TEST = OUTPUT / "tables" / "event_study_pretrends.csv"
OUT_DENEAULT = OUTPUT / "tables" / "deneault_replication.csv"
FIGURES = OUTPUT / "figures"          # PNG, for quick viewing
PAPER_FIGURES = PAPER / "figures"     # PDF, for the paper
REF = -1          # omitted event time (reference class)
DOSE_E = {-3, -2}  # dose classes
OUTCOMES = {"fcr": "FAFSA completion rate", "enroll": "College-going rate"}
SPECS = {"main": ("CCD grade-12 denominator", "#2a78d6"), "grad_denom": ("Graduate denominator", "#eb6834"),
         "clean_dose": ("Dose off COVID/2024 classes", "#1baa7a")}
COLOR = {"text": "#0b0b0b", "muted": "#52514e", "grid": "#e4e3df", "surface": "#ffffff"}
X_LABEL = "Event time (e = 0: first covered class; e = −1 omitted)"


def save(fig, stem):
    """Write a figure as PDF (vector, output/paper/figures, for the paper) and PNG (output/figures, for quick
    viewing); return the PDF path."""
    for folder, ext in ((PAPER_FIGURES, "pdf"), (FIGURES, "png")):
        folder.mkdir(parents=True, exist_ok=True)
        fig.savefig(folder / f"{stem}.{ext}", dpi=150)
    plt.close(fig)
    return PAPER_FIGURES / f"{stem}.pdf"


def load_step8():
    """Step 8 as a module (file name starts with a digit, so load it by path)."""
    spec = importlib.util.spec_from_file_location("reduced_form", ROOT / "code" / "08_reduced_form.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_reference_class(df):
    """Stop if an estimated state's reference class (step 5) is not the class before its first covered class.

    The event study omits e = REF = -1, so it is the reference class only when reference_class equals
    first_covered_class - 1. Step 5 skips a partial-rollout class when it picks the reference class
    (only Colorado has one, and it is excluded), which would make the two differ."""
    est = df[~df["state"].isin(rf.fs.EXCLUDE_STATES)]
    bad = est.loc[est["reference_class"] - est["first_covered_class"] != REF, "state"].unique()
    if len(bad):
        raise ValueError(f"reference class is not e = {REF} in {sorted(bad)}: measure event time from "
                         "reference_class there, or exclude the state")


def es_name(k):
    """Regressor name for event time k (e.g. es_m3, es_p0)."""
    return f"es_{'m' if k < 0 else 'p'}{abs(k)}"


def es_sample(df, schools, controls, y):
    """All classes of the given schools with y, controls, and weight present,
    excluding partial-rollout and post-repeal classes; prints rows dropped."""
    d = df[df["school_id"].isin(schools)]
    n0 = len(d)
    d = d[~d["partial_rollout"] & ~d["after_repeal"]]
    n1 = len(d)
    d = d[d[[y, "dose", "weight", *controls]].notna().all(axis=1)].copy()
    print(f"    {y}: {n0:,} rows of {len(schools):,} sample schools -> {n1:,} without partial-rollout/"
          f"post-repeal classes -> {len(d):,} with outcome and controls")
    return d


def wald(fit, names, n_clusters):
    """Cluster-robust Wald F test that the named coefficients are all zero."""
    if not names:
        return np.nan, np.nan
    b = fit.coef()[names].to_numpy()
    idx = [list(fit.coef().index).index(n) for n in names]
    v = fit._vcov[np.ix_(idx, idx)]
    f = float(b @ np.linalg.solve(v, b)) / len(names)
    return f, float(stats.f.sf(f, len(names), n_clusters - 1))


def event_study(d, controls, y, dose_e=DOSE_E):
    """Fit the event study on one state's sample; returns (coefficient rows, test rows).
    dose_e: event times of the spec's dose classes, left out of pre_no_dose."""
    ks = sorted(k for k in d["e"].dropna().unique() if k != REF)
    if REF not in set(d["e"]) or not ks:
        return None
    for k in ks:
        d[es_name(k)] = d["dose"] * (d["e"] == k)
    fml = f"{y} ~ " + " + ".join([es_name(k) for k in ks] + controls) + " | school_id + class_year"
    fit = pf.feols(fml, data=d, weights="weight", vcov={"CRV1": "school_id"})
    g = d["school_id"].nunique()
    crit = stats.t.ppf(0.975, g - 1)
    by_e = d.groupby("e").agg(class_year=("class_year", "first"), n_schools=("school_id", "nunique"))
    coefs = [{"e": REF, "beta": 0.0, "se": 0.0}] + [
        {"e": k, "beta": fit.coef()[es_name(k)], "se": fit.se()[es_name(k)]} for k in ks]
    coefs = pd.DataFrame(coefs).merge(by_e, left_on="e", right_index=True).sort_values("e")
    coefs["ci_lo"] = coefs["beta"] - crit * coefs["se"]
    coefs["ci_hi"] = coefs["beta"] + crit * coefs["se"]
    coefs["post"] = coefs["e"] >= 0
    tests = []
    for test, keep in {"pre_all": lambda k: k <= -2,
                       "pre_no_dose": lambda k: k <= -2 and k not in dose_e}.items():
        names = [es_name(k) for k in ks if keep(k)]
        f, p = wald(fit, names, g)
        tests.append({"test": test, "n_coefs": len(names), "F": f, "p": p,
                      "classes": ",".join(str(int(k)) for k in ks if keep(k))})
    meta = {"n_obs": int(fit._N), "n_schools_total": g}
    return coefs.assign(**meta), pd.DataFrame(tests).assign(**meta)


def draw_panel(ax, c, specs, baseline, extra_e, title):
    """One event-study panel: beta_k with 95% CIs by event time for each spec in c (one state x outcome).
    Grey band: the baseline dose classes (if baseline); green bands: event times in extra_e."""
    ax.set_facecolor(COLOR["surface"])
    ax.axhline(0, color=COLOR["muted"], lw=0.8)
    ax.axvline(-0.5, color=COLOR["muted"], lw=0.8, ls=":")
    if baseline:
        ax.axvspan(-3.5, -1.5, color=COLOR["grid"], lw=0)   # baseline dose classes
    for k in extra_e:
        ax.axvspan(k - 0.5, k + 0.5, color=SPECS["clean_dose"][1], alpha=0.15, lw=0)
    for i, spec in enumerate(specs):
        label, color = SPECS[spec]
        cs = c[c["spec"] == spec]
        x = cs["e"] + (i - (len(specs) - 1) / 2) * 0.22   # side by side so the CIs don't overlap
        ax.vlines(x, cs["ci_lo"], cs["ci_hi"], color=color, lw=2)
        ax.plot(x, cs["beta"], "o-", color=color, lw=2, ms=5, mec=COLOR["surface"], mew=1.5, label=label)
    ax.set_title(title, fontsize=10, color=COLOR["text"], loc="left")
    ax.tick_params(labelsize=8, colors=COLOR["muted"])
    for side in ["top", "right"]:
        ax.spines[side].set_visible(False)
    for side in ["left", "bottom"]:
        ax.spines[side].set_color(COLOR["grid"])


def plot_states(coef, states, spec="main", name="la_in"):
    """One figure for a few states: rows = states, columns = outcomes, one spec (default: CCD grade-12
    denominator). Grey band: dose classes. Writes output/figures/event_study_{name}.pdf and .png."""
    fig, axes = plt.subplots(len(states), len(OUTCOMES), figsize=(4.6 * len(OUTCOMES), 2.9 * len(states)),
                             squeeze=False, facecolor=COLOR["surface"])
    for row, st in zip(axes, states):
        for ax, y in zip(row, OUTCOMES):
            c = coef[(coef["state"] == st) & (coef["outcome"] == y) & (coef["spec"] == spec)]
            draw_panel(ax, c, [spec], True, set(), f"{STATE_NAMES[st]}: {OUTCOMES[y]}")
            ax.set_ylabel("Coefficient on dose × class", fontsize=8, color=COLOR["muted"])
    fig.supxlabel(X_LABEL, fontsize=9, color=COLOR["text"])
    fig.tight_layout()
    return save(fig, f"event_study_{name}")


def plot(coef, y, specs, suffix="", extra_dose=None):
    """Small multiples, one panel per state: beta_k with 95% CIs by event time for
    the given specs (states with any of them). Grey band: the baseline dose classes
    (e = -3, -2), drawn when a baseline-dose spec (main, grad_denom) is plotted;
    extra_dose {state: event times} adds green bands (the clean dose classes)."""
    baseline = any(sp in ("main", "grad_denom") for sp in specs)
    coef = coef[coef["spec"].isin(specs)]
    states = [s for s in STUDY_STATES if s in set(coef.loc[coef["outcome"] == y, "state"])]
    ncol = 4
    nrow = -(-len(states) // ncol)
    fig, axes = plt.subplots(nrow, ncol, figsize=(3.2 * ncol, 2.6 * nrow), squeeze=False, facecolor=COLOR["surface"])
    for ax, st in zip(axes.flat, states):
        draw_panel(ax, coef[(coef["outcome"] == y) & (coef["state"] == st)], specs, baseline,
                   (extra_dose or {}).get(st, set()), STATE_NAMES[st])
    for ax in axes.flat[len(states):]:
        ax.set_visible(False)
    legend = {}   # every spec drawn in any panel (clean_dose is not in every state)
    for ax in axes.flat[:len(states)]:
        legend.update(zip(*reversed(ax.get_legend_handles_labels())))
    if len(legend) > 1:   # one series needs no legend: the paper's note names it
        fig.legend(legend.values(), legend.keys(), loc="upper center", ncol=len(legend), frameon=False,
                   fontsize=9, labelcolor=COLOR["text"])
    fig.supxlabel(X_LABEL, fontsize=9, color=COLOR["text"])
    fig.supylabel(f"Coefficient on dose × class: {OUTCOMES[y]}", fontsize=9, color=COLOR["text"])
    fig.tight_layout(rect=(0, 0, 1, 0.95) if len(legend) > 1 else (0, 0, 1, 1))
    return save(fig, f"event_study_{y}{suffix}")


rf = load_step8()


# Louisiana replication of Deneault (2023), one step at a time toward her specification (paper appendix):
# (label, steps 6/8 spec, college-going outcome). FAFSA completion is fcr in every step.
DENEAULT_STEPS = [("Window 2015-2019 (main specification)", "main", "enroll"),
                  ("Deneault's sample screens", "deneault", "enroll"),
                  ("Deneault's outcome: share of the 9th-grade cohort enrolled", "deneault", "penroll"),
                  ("Common window (e = -3 to 0)", "common_window", "enroll")]


def deneault_replication(df):
    """For each DENEAULT_STEPS step and outcome, on the step's Louisiana estimation sample (steps 6/8: window
    classes only, its screens and controls): the pooled dose x post beta (step 6's `estimate`) and Deneault's
    equation (2), one dose x class effect per class with 2017 (e = -1) omitted (`event_study`), keeping 2018
    (e = 0) and 2019 (e = 1). The pooled beta is in effect a weighted average of the per-class post effects
    measured against the average pre-period gap rather than 2017 alone. 2019 is blank where the window ends in 2018."""
    la, rows = df[df["state"] == "LA"], []
    for step, (label, spec, y_rf) in enumerate(DENEAULT_STEPS, 1):
        screens, controls = rf.fs.SPECS[spec][0], rf.fs.spec_controls(spec, "LA")
        base = rf.fs.sample(rf.fs.spec_panel(la, spec), screens, controls)
        for outcome, y in [("fafsa_completion", "fcr"), ("college_enrollment", y_rf)]:
            d = base if y == "fcr" else rf.outcome_sample(base, y)
            pooled = rf.fs.estimate(d, controls, y)
            coefs = event_study(d.copy(), controls, y)[0].set_index("class_year")
            g = coefs["n_schools_total"].iloc[0]
            row = {"step": step, "label": label, "spec": spec, "outcome": outcome, "y": y,
                   "beta_post": pooled["beta"], "se_post": pooled["se"], "p_post": pooled["p"],
                   "n_schools": pooled["n_schools"], "classes": pooled["classes"]}
            for c in (2018, 2019):
                b, se = (coefs.loc[c, "beta"], coefs.loc[c, "se"]) if c in coefs.index else (np.nan, np.nan)
                row |= {f"beta_{c}": b, f"se_{c}": se, f"p_{c}": 2 * stats.t.sf(abs(b / se), g - 1) if se > 0 else np.nan}
            rows.append(row)
    out = pd.DataFrame(rows)
    out.to_csv(OUT_DENEAULT, index=False)
    print("\nLouisiana replication of Deneault (2023): pooled and 2018/2019 effects by step")
    print(out[["step", "outcome", "y", "beta_post", "beta_2018", "beta_2019", "n_schools", "classes"]].round(3).to_string(index=False))
    return out


def main():
    df = rf.prepare(rf.merge_outcomes())
    check_reference_class(df)
    deneault_replication(df)
    g = rf.with_graduate_denominator(df)
    coef_rows, test_rows, clean_e = [], [], {}
    for st, spec in [(s, sp) for s in STUDY_STATES if s not in rf.fs.EXCLUDE_STATES for sp in SPECS]:
        if not rf.fs.runs(df[df["state"] == st], spec):
            continue
        panel = g if spec == "grad_denom" else rf.fs.spec_panel(df, spec)
        base, _, controls, _ = (rf.grad_sample(df, g, st) if spec == "grad_denom"
                                else rf.state_sample(df, st, spec))
        if base["school_id"].nunique() < 2 or not base["post"].any() or base["post"].all():
            print(f"  {st} {spec}: no first-stage sample (no counts or no pre and post classes); skipped")
            continue
        schools = set(base["school_id"])
        print(f"  {st} {spec}: {len(schools):,} first-stage schools")
        for y in OUTCOMES:
            d = es_sample(panel[panel["state"] == st], schools, controls, y)
            cls = ["dose_clean_class_1", "dose_clean_class_2"] if spec == "clean_dose" else ["dose_class_1", "dose_class_2"]
            r0 = base.iloc[0]
            dose_e = {int(r0[c] - r0["first_covered_class"]) for c in cls}
            if spec == "clean_dose":
                clean_e[st] = dose_e
            res = event_study(d, controls, y, dose_e) if len(d) else None
            if res is None:
                print(f"    {y}: no class besides the reference class; skipped")
                continue
            for rows, part in zip([coef_rows, test_rows], res):
                rows.append(part.assign(state=st, spec=spec, outcome=y))
    coef = pd.concat(coef_rows, ignore_index=True)
    tests = pd.concat(test_rows, ignore_index=True)
    lead = ["state", "spec", "outcome"]
    coef = coef[lead + [c for c in coef if c not in lead]]
    tests = tests[lead + [c for c in tests if c not in lead]]
    coef.to_csv(OUT_COEF, index=False)
    tests.to_csv(OUT_TEST, index=False)
    # two figures per outcome: the two denominators, and the clean dose alone
    # (grade-12 denominator; states where it moves the dose classes)
    paths = [plot(coef, y, ["main", "grad_denom"]) for y in OUTCOMES]
    paths += [plot(coef, y, ["main"], "_main") for y in OUTCOMES]   # grade-12 denominator alone
    paths.append(plot_states(coef, ["LA", "IN"]))                    # Louisiana and Indiana, both outcomes
    clean_states = set(coef.loc[coef["spec"] == "clean_dose", "state"])
    paths += [plot(coef[coef["state"].isin(clean_states)], y, ["clean_dose"], "_clean_dose", clean_e)
              for y in OUTCOMES]

    wide = tests.pivot_table(index=["state", "outcome"], columns=["test", "spec"], values="p", sort=False)
    print("\nPre-trend tests (p-values; pre_no_dose excludes e = -3, -2)")
    print(wide.round(3).to_string())
    print(f"\nWrote {OUT_COEF.relative_to(ROOT)}, {OUT_TEST.relative_to(ROOT)}, "
          + ", ".join(str(p.relative_to(ROOT)) for p in paths))


if __name__ == "__main__":
    main()
