"""Coverage of school-level 4-year graduation rates (ACGR) for a graduation outcome.

For each pooled state and each class in its estimation windows (common window
e = -3 ... 0; Deneault's adds e = -4 and +1), lists which sources have school-level
4-year graduation rates and, where a reader or a simple count is cheap, how many
schools:
  state     the state's own file on disk (class read from the file name or reader)
  edfacts   EDFacts via Urban Institute (classes 2011-2020; rates in ranges)
  ede       ED Data Express Data Library file (class 2021 only)
Exploratory, but run by run.sh so its table stays current. Writes output/tables/graduation_coverage.csv.

Usage (from the repository root):
    uv run --locked python code/explore/graduation_coverage.py
"""

import re
import sys
import zipfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import DERIVED, OUTPUT, RAW  # noqa: E402
import state_files as sf  # noqa: E402

OUT = OUTPUT / "tables" / "graduation_coverage.csv"
POOLED = ["LA", "IL", "AL", "TX", "CA", "IN", "NH", "NE", "OK", "NY", "NJ"]
FIPS = {"LA": 22, "IL": 17, "AL": 1, "TX": 48, "CA": 6, "IN": 18, "NH": 33, "NE": 31, "OK": 40, "NY": 36, "NJ": 34}


def files_by_class(folder, pattern):
    """{class: 'file'} for files in folder whose name gives the class via pattern (group 1)."""
    out = {}
    for p in (RAW / folder).glob("*"):
        m = re.search(pattern, p.name)
        if m:
            y = int(m[1])
            out[y if y > 1000 else 2000 + y] = "file"
    return out


def state_counts():
    """{state: {class: n schools or 'file'}} from the state's own graduation-rate files."""
    so = pd.read_parquet(DERIVED / "state_outcomes.parquet")
    cnt = {st: so[(so.state == st) & so.grad_rate.notna()].groupby("class_year").size().to_dict()
           for st in ["LA", "NJ"]}
    al = sf.al_cohort_grad()
    cnt["AL"] = al.groupby("class_year").size().to_dict()
    il = {}
    for y in sf.il_report_years():
        d = sf.il_report_card(y)
        if "grad_rate_4yr" in d:
            il[y] = int((d["type"].astype(str).str.strip().eq("School") & d["grad_rate_4yr"].notna()).sum())
    cnt["IL"] = {y: n for y, n in il.items() if n}
    ne = {}
    for p in (RAW / "NE" / "nde_nep").glob("Cohort_*"):
        d = pd.read_csv(p, encoding="latin-1", sep=None, engine="python")
        d.columns = [re.sub(r"[^a-z]", "", c.lower()) for c in d.columns]   # headers change across years
        if d.columns[0] == "st":       # 2019-20 file has no header row: same columns as 2015-2023
            d = pd.read_csv(p, encoding="latin-1", header=None).iloc[:, :12]
            d.columns = ["type", "schoolyear", "county", "district", "school", "agencyname", "graduationcohort",
                         "cohortyear", "description", "graduationcount", "graduationpct", "dataasof"]
        lvl = "level" if "level" in d else "type"
        grp = "subgroupdescription" if "subgroupdescription" in d else "description"
        d = d[(d[lvl] == "SC") & d[grp].astype(str).str.lower().str.startswith("all") & (d["cohortyear"] == 4)]
        ne[int(str(p.stem)[-4:])] = len(d)
    cnt["NE"] = ne
    ca = {}
    for p in (RAW / "CA" / "cde_acgr").glob("acgr_class*.txt"):
        d = pd.read_csv(p, sep="\t", usecols=["AggregateLevel", "ReportingCategory"], dtype=str)
        ca[int(p.stem[-4:])] = int(((d.AggregateLevel == "S") & (d.ReportingCategory == "TA")).sum())
    cnt["CA"] = ca
    cnt["TX"] = files_by_class("TX/tea_grad", r"campus_4yr_class(\d{4})")
    cnt["IN"] = {**files_by_class("IN/idoe_archive", r"^(\d{4})"), **files_by_class("IN/idoe_data_center", r"^(\d{4}).*Grad")}
    cnt["NH"] = files_by_class("NH/manual/iplatform_cohort_counts", r"class(\d{4})")
    cnt["NY"] = files_by_class("NY/nysed_downloads", r"^\d\d-(\d\d)_gradrate")   # 24-25_gradrate = class 2025 (label to verify)
    cnt["OK"] = {}
    return cnt


def edfacts_counts():
    """{(state, class): (n schools, n with an exact rate)} from Urban's EDFacts files and the EDE 2021 file."""
    out = {}
    for p in sorted((RAW / "US" / "edfacts_acgr_urban").glob("schools_edfacts_grad_rates_*.csv")):
        d = pd.read_csv(p, usecols=lambda c: c in {"fips", "race", "disability", "econ_disadvantaged", "lep",
                                                    "homeless", "foster_care", "grad_rate_low", "grad_rate_high"})
        for c in ["race", "disability", "econ_disadvantaged", "lep", "homeless", "foster_care"]:
            if c in d:
                d = d[d[c] == 99]
        d = d[d["grad_rate_low"] >= 0]
        y = int(p.stem[-4:]) + 1                                  # Urban year Y = class Y + 1
        for st, f in FIPS.items():
            s = d[d.fips == f]
            out[(st, y, "edfacts")] = (len(s), int((s.grad_rate_low == s.grad_rate_high).sum()))
    z = next((RAW / "US" / "edfacts_acgr_ede").glob("*.zip"))
    with zipfile.ZipFile(z) as zf:
        d = pd.read_csv(zf.open(next(n for n in zf.namelist() if n.endswith(".csv"))), dtype=str)
    d = d[(d["Subgroup"] == "All Students in School") & (d["NCES SCH ID"] != "000000000000")]
    for st in FIPS:
        s = d[d["State"].str.upper() == {"LA": "LOUISIANA", "IL": "ILLINOIS", "AL": "ALABAMA", "TX": "TEXAS",
                                         "CA": "CALIFORNIA", "IN": "INDIANA", "NH": "NEW HAMPSHIRE", "NE": "NEBRASKA",
                                         "OK": "OKLAHOMA", "NY": "NEW YORK", "NJ": "NEW JERSEY"}[st]]
        out[(st, 2021, "ede")] = (len(s), int(s["Value"].str.fullmatch(r"\d+%").sum()))
    return out


def main():
    timing = pd.read_parquet(DERIVED / "policy_timing.parquet").drop_duplicates("state").set_index("state")
    state, fed = state_counts(), edfacts_counts()
    rows = []
    for st in POOLED:
        fc = int(timing.loc[st, "first_covered_class"])
        for e in range(-4, 2):
            y = fc + e
            s = state[st].get(y)
            ed, ede = fed.get((st, y, "edfacts")), fed.get((st, y, "ede"))
            rows.append({"state": st, "class_year": y, "e": e, "common_window": -3 <= e <= 0,
                         "state_file": s if s is not None else "",
                         "edfacts_schools": ed[0] if ed and ed[0] else "", "edfacts_exact": ed[1] if ed and ed[0] else "",
                         "ede_schools": ede[0] if ede and ede[0] else "", "ede_exact": ede[1] if ede and ede[0] else ""})
    out = pd.DataFrame(rows)
    out.to_csv(OUT, index=False)
    out["cell"] = [("S" if r.state_file != "" else "") + ("E" if r.edfacts_schools != "" or r.ede_schools != "" else "")
                   or "-" for r in out.itertuples()]
    print(out.pivot(index="state", columns="e", values="cell").reindex(POOLED).to_string())
    print(f"\nWrote {OUT} ({len(out)} rows). S = state file, E = EDFacts (Urban or EDE), - = none")


if __name__ == "__main__":
    main()
