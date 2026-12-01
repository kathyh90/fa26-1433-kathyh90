"""Graduation outcome: the federal 4-year adjusted cohort graduation rate (ACGR).

Does the mandate change how many students graduate on time? Each state's own
school-level ACGR file is read with the federal definition (state_files.GRAD_READERS:
the federal rate where a state also publishes a state rate, regular diplomas only),
linked to CCD the same way as the enrollment outcomes (step 7), and used as an
outcome in the main dose x post specification (steps 6 and 8):

    gradrate_it = b * D_i * Post_t + controls_it + school_i + class_t + error,

gradrate = ACGR / 100 (bounded values coded as Deneault codes them, state_files.midpoint),
on the first-stage sample of each spec, limited to classes with the outcome and schools
with it in all of them (step 8's outcome_sample). Specs: common_window (pooling input)
and main (Deneault's window). The graduate counts used as the FAFSA denominator
(grad_denom, step 8) are not changed. Oklahoma publishes no school ACGR for its window.

Checks:
  - EDFacts: each state's rate vs. EDFacts ACGR for the same school and class (Urban
    Institute files, classes 2011-2020, rates in ranges; ED Data Express, class 2021):
    share of exact state rates inside the EDFacts range, correlation with its midpoint.
  - Pre-trends: step 11's event study on the main sample's schools (all their classes).

Writes data/derived/graduation_rates.parquet (key: state, class_year, code),
output/tables/graduation_by_state.csv, graduation_edfacts_check.csv,
graduation_pretrends.csv.

Usage (from the repository root):
    uv run --locked python code/17_graduation.py
"""

import importlib.util
import zipfile

import duckdb
import numpy as np
import pandas as pd

import state_files as sf
from config import DERIVED, OUTPUT, RAW, ROOT

OUT_RATES = DERIVED / "graduation_rates.parquet"
OUT = OUTPUT / "tables" / "graduation_by_state.csv"
OUT_CHECK = OUTPUT / "tables" / "graduation_edfacts_check.csv"
OUT_PRE = OUTPUT / "tables" / "graduation_pretrends.csv"
SPECS = ["common_window", "main"]
# EDFacts files New York's August (summer-graduate) outcome under the next school year: NYSED's
# class-2019 rate (2015 cohort, outcome as of August 2019) is EDFacts SY 2019-20. Checked 2026-11-19:
# 96% of NY rates fall in the EDFacts range with this lag, 41% without; other states match unlagged.
EDFACTS_LAG = {"NY": 1}
Y = "gradrate"


def load(name, file):
    """A pipeline step as a module (file names start with a digit, so load by path)."""
    spec = importlib.util.spec_from_file_location(name, ROOT / "code" / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


outcomes = load("state_outcomes", "07_build_state_outcomes.py")
rf = load("reduced_form", "08_reduced_form.py")
es = load("event_study", "11_event_study.py")


def build_rates():
    """Read every state's federal ACGR, dedupe, link to CCD; prints rows per step."""
    ccd = sf.ccd_codes()
    parts = []
    for st, reader in sf.GRAD_READERS.items():
        d = reader()
        print(f"{st}: {len(d):,} school rows read, classes {d['class_year'].min()}-{d['class_year'].max()}")
        d = outcomes.linked(st, d, ccd, f"{st} ACGR", **sf.LINK_OPTIONS.get(st, {}))
        n0 = len(d)
        d = d[d["grad_rate"].le(100) | d["grad_rate"].isna()]
        if len(d) < n0:
            print(f"  dropped {n0 - len(d)} rows with a rate above 100 (publisher errors)")
        parts.append(d.assign(state=st))
    out = pd.concat(parts, ignore_index=True)
    out["grad_rate_coded"] = sf.midpoint(out["grad_rate"], out["grad_rate_bound"].fillna(""))
    out.to_parquet(OUT_RATES, index=False)
    print(f"Wrote {OUT_RATES.name}: {len(out):,} rows; linked to CCD: {out['school_id'].notna().mean():.3f}")
    return out


def edfacts_rates():
    """EDFacts school ACGR (all students): school_id, class_year, low, high, midpoint."""
    frames = []
    for p in sorted((RAW / "US" / "edfacts_acgr_urban").glob("schools_edfacts_grad_rates_*.csv")):
        d = pd.read_csv(p, usecols=lambda c: c in {"ncessch", "race", "disability", "econ_disadvantaged", "lep",
                                                    "homeless", "foster_care", "grad_rate_low", "grad_rate_high"},
                        dtype={"ncessch": str})
        for c in ["race", "disability", "econ_disadvantaged", "lep", "homeless", "foster_care"]:
            if c in d:
                d = d[d[c] == 99]
        d = d[d["grad_rate_low"] >= 0]
        frames.append(pd.DataFrame({"nces_id": d["ncessch"].str.zfill(12), "class_year": int(p.stem[-4:]) + 1,
                                    "low": d["grad_rate_low"], "high": d["grad_rate_high"]}))
    z = next((RAW / "US" / "edfacts_acgr_ede").glob("*.zip"))
    with zipfile.ZipFile(z) as zf:
        d = pd.read_csv(zf.open(next(n for n in zf.namelist() if n.endswith(".csv"))), dtype=str)
    d = d[d["Subgroup"] == "All Students in School"]
    v = d["Value"].str.replace("%", "").str.extract(r"^(?P<op>[<>]=?)?(?P<a>\d+)(?:-(?P<b>\d+))?$")
    a, b = pd.to_numeric(v["a"]), pd.to_numeric(v["b"])
    low = a.where(v["op"].isna() | v["op"].str.startswith(">"), 0)
    high = b.fillna(a.where(v["op"].isna() | v["op"].str.startswith("<"), 100))
    frames.append(pd.DataFrame({"nces_id": d["NCES SCH ID"], "class_year": 2021, "low": low, "high": high}).dropna())
    e = pd.concat(frames, ignore_index=True)
    ids = duckdb.sql(f"select distinct nces_id, class_year, school_id from '{DERIVED / 'ccd_school_panel.parquet'}'").df()
    ids["nces_id"] = ids["nces_id"].astype(str).str.zfill(12)
    e = e.merge(ids, on=["nces_id", "class_year"])
    return e.assign(mid=(e["low"] + e["high"]) / 2).drop_duplicates(["school_id", "class_year"])


def edfacts_check(rates):
    """By state: overlap with EDFacts, share of exact state rates inside the EDFacts range
    (allowing 0.5 for rounding), and correlation with the EDFacts midpoint."""
    e = edfacts_rates()
    r = rates.dropna(subset=["school_id", "grad_rate"])
    r = r.assign(class_year=r["class_year"] + r["state"].map(EDFACTS_LAG).fillna(0).astype(int))
    m = r.merge(e, on=["school_id", "class_year"])
    exact = m[m["grad_rate_bound"].fillna("") == ""]
    rows = []
    for st, g in exact.groupby("state"):
        inside = g["grad_rate"].between(g["low"] - 0.5, g["high"] + 0.5)
        rows.append({"state": st, "classes": f"{g['class_year'].min()}-{g['class_year'].max()}",
                     "n_school_years": len(g), "share_inside_range": inside.mean(),
                     "corr_with_midpoint": g["grad_rate"].corr(g["mid"]),
                     "mean_state_minus_mid": (g["grad_rate"] - g["mid"]).mean()})
    return pd.DataFrame(rows)


def estimates(rates):
    """Dose x post on the graduation rate per state and spec; event-study pre-trends (main)."""
    df = rf.prepare(pd.read_parquet(rf.PANEL_OUT))
    g = (rates.dropna(subset=["school_id", "grad_rate_coded"]).sort_values("cohort", ascending=False)
         .drop_duplicates(["state", "class_year", "school_id"]))
    n0 = len(df)
    df = df.merge(g[["state", "class_year", "school_id", "grad_rate_coded"]], on=["state", "class_year", "school_id"],
                  how="left", validate="1:1")
    assert len(df) == n0
    df[Y] = df.pop("grad_rate_coded") / 100
    print(f"\nPanel {n0:,} rows; {df[Y].notna().sum():,} with a graduation rate (left join, no rows added or dropped)")
    rows, pre = [], []
    for st in sf.GRAD_READERS:
        for spec in SPECS:
            base, _, controls, _ = rf.state_sample(df, st, spec)
            d = rf.outcome_sample(base, Y) if len(base) else None
            if d is None:
                print(f"  {st} {spec}: no pre and post classes with a graduation rate; skipped")
                continue
            r = rf.fs.estimate(d, controls, y=Y)
            rows.append({"state": st, "spec": spec, **{k: r[k] for k in ["beta", "se", "p", "n_obs", "n_schools", "classes"]},
                         "schools_first_stage_sample": base["school_id"].nunique(), "mean_gradrate_pre": r[f"mean_{Y}_pre"],
                         "mean_dose": r["mean_dose"]})
            print(f"  {st} {spec}: {base['school_id'].nunique():,} first-stage schools -> {r['n_schools']:,} with the "
                  f"rate in classes {r['classes']}; beta {r['beta']:.3f} (SE {r['se']:.3f})")
            if spec == "main":
                e = es.es_sample(rf.fs.spec_panel(df[df["state"] == st], spec), set(base["school_id"]), controls, Y)
                res = es.event_study(e, controls, Y) if len(e) else None
                if res is not None:
                    pre.append(res[1].assign(state=st))
    return pd.DataFrame(rows), pd.concat(pre, ignore_index=True) if pre else pd.DataFrame()


def main():
    rates = build_rates()
    check = edfacts_check(rates)
    check.to_csv(OUT_CHECK, index=False)
    print("\nState ACGR vs. EDFacts (same school and class):")
    print(check.round(3).to_string(index=False))
    est, pre = estimates(rates)
    est.to_csv(OUT, index=False)
    pre.to_csv(OUT_PRE, index=False)
    print(f"\nWrote {OUT.name} ({len(est)} rows), {OUT_CHECK.name}, {OUT_PRE.name}")
    print(est.pivot(index="state", columns="spec", values="beta").round(3).to_string())


if __name__ == "__main__":
    main()
