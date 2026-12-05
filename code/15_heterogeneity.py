"""Heterogeneity by school traits within each state (triple difference).

For each state, outcome y (fcr: first stage; enroll: reduced form), and school
trait Z (fixed per school, measured in the sample's pre-mandate classes):

    y_it = b * D_i*Post_t + theta * D_i*Post_t*Z_i + sum_c g_c * 1[class = c]*Z_i
           + controls_it + school_i + class_t + error,

with the spec's controls, weights, and school-clustered SEs (steps 6 and 8).
The class x Z terms let high- and low-Z schools follow different statewide
trends, so theta compares the dose effect across Z at the same dose, not the
groups' trends. Versions of Z (DECISIONS 2026-12-04, heterogeneity as in Meager 2019, Sec. V.A):
  median    1 if the school is above the state median (rural, charter: the indicator)   within-state
  zscore    (Z - state mean) / state SD, Z winsorized at the state's 1st/99th percentiles  within-state
            (not for binary traits)
  absolute  (Z - common center) / ABSOLUTE_UNITS[trait], same winsorizing; only for traits measured
            the same way in every state (not FRL poverty); the center is the median school across all
            states' first-stage samples, so b and theta mean the same Z in every state
so b is the effect at Z = 0 (low group, the state mean, or the common center) and b + theta at Z = 1.

Traits from the panel (pre-mandate classes of the sample, school mean; DECISIONS 2026-11-19):
  poverty   share_frl                   rural    NCES locale 41-43 (any pre class)
  hispanic  share_hispanic              size     enroll_total
  charter   CCD charter flag (any pre class)
Traits from federal files (step-4 NCES ID; each state uses the newest file whose
school year ends no later than its reference class, e = -1, else the oldest;
built in external_traits(), saved to data/derived/school_traits.parquet):
  nbhd_poverty  -IPR_EST (percent), NCES EDGE school neighborhood poverty (income-to-poverty
                ratio of the area around the school; higher = poorer), 2015-16 to 2021-22
  counselors    counselor FTE per 100 students, CRDC (2015-16, 2017-18, 2020-21, 2021-22)
  el_share      English learners / students, CRDC (same years); both missing where CRDC
                enrollment < 50. NCES ID = LEAID + SCHID (2015-16 COMBOKEY is corrupted)
  dist_2yr, dist_4yr  km to the nearest public degree-granting 2-year / 4-year college
                (IPEDS HD of the reference class's fall; school location from EDGE geocodes)
Specification: common_window (e = -3 ... 0, the pooling input; HET_SPEC).

Pre-trend check by group (median version): step 11's event study run separately
on the high- and low-Z schools; pre_no_dose p-values (classes <= -4) are reported.

Writes output/tables/heterogeneity_by_state.csv (one row per state, outcome,
dimension, version) and output/tables/heterogeneity_pretrends.csv (one row per
state, outcome, dimension, group). Pooled across states by code/16_pool_heterogeneity.R.

Usage (from the repository root):
    uv run --locked python code/15_heterogeneity.py
"""

import importlib.util
import io
import re
import zipfile

import numpy as np
import pandas as pd
import pyfixest as pf

from config import DERIVED, OUTPUT, RAW, ROOT, STUDY_STATES

HET_SPEC = "common_window"
OUT = OUTPUT / "tables" / "heterogeneity_by_state.csv"
OUT_PRE = OUTPUT / "tables" / "heterogeneity_pretrends.csv"
TRAITS_OUT = DERIVED / "school_traits.parquet"
US = RAW / "US"
OUTCOMES = ["fcr", "enroll"]
MIN_GROUP = 10   # schools needed in each group (or in the state, for zscore)


def load(name, file):
    """A pipeline step as a module (file names start with a digit, so load by path)."""
    spec = importlib.util.spec_from_file_location(name, ROOT / "code" / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rf = load("reduced_form", "08_reduced_form.py")
es = load("event_study", "11_event_study.py")

# Trait name -> function of a school's pre-mandate rows returning its value.
TRAITS = {
    "poverty": lambda g: g["share_frl"].mean(),
    "hispanic": lambda g: g["share_hispanic"].astype(float).mean(),
    "size": lambda g: g["enroll_total"].astype(float).mean(),
    "rural": lambda g: float(g["locale"].astype(str).str.startswith("4").any()),
    "charter": lambda g: float(g["charter"].fillna(False).astype(bool).any()),
}
EXTERNAL = ["nbhd_poverty", "counselors", "el_share", "dist_2yr", "dist_4yr"]
BINARY = {"rural", "charter"}
# One unit of Z in the absolute version, in the trait's levels. FRL poverty is left out: community
# eligibility and direct certification make the FRL share incomparable across states.
ABSOLUTE_UNITS = {
    "hispanic": 0.10,       # 10 percentage points of Hispanic students
    "el_share": 0.10,       # 10 percentage points of English learners
    "nbhd_poverty": 100,    # neighborhood income 1x the poverty line lower (IPR in percent)
    "size": 500,            # 500 more students
    "counselors": 0.1,      # 0.1 more counselor FTE per 100 students (1 per 1,000)
    "dist_2yr": 10,         # 10 km farther from a public 2-year college
    "dist_4yr": 10,         # 10 km farther from a public 4-year college
}


# ---- Traits from federal files -------------------------------------------------------------
def num(s):
    """Numeric with CRDC/EDGE negative reserve codes (-3, -5, -9, ...) as missing."""
    s = pd.to_numeric(s, errors="coerce")
    return s.where(s >= 0)


def read_crdc(year):
    """CRDC school file for school year ending in `year`: NCES ID, EL share, counselors per 100 students."""
    path = US / "crdc" / f"{year - 1}-{year % 100:02d}-crdc-data.zip"
    with zipfile.ZipFile(path) as z:
        csvs = [n for n in z.namelist() if n.lower().endswith(".csv")]
        def read(pat, ids=True):
            name = next(n for n in csvs if re.search(pat, n))
            hdr = z.open(name).readline().decode("latin-1").replace('"', "").strip().split(",")
            keep = [c for c in hdr if c in ({"COMBOKEY", "LEAID", "SCHID"} if ids else {"COMBOKEY"})
                    or c == "SCH_FTECOUNSELORS" or re.fullmatch(r"SCH_ENR_(HI|AM|AS|HP|BL|WH|TR|LEP|EL)_[MFX]", c)]
            return pd.read_csv(z.open(name), usecols=keep, dtype=str, encoding="latin-1")
        if year == 2016:                    # one file for all modules
            d = read(r"School Data\.csv$")
        else:
            d = read(r"/Enrollment\.csv$").merge(read(r"School Support\.csv$", ids=False), on="COMBOKEY")
    race = [c for c in d if re.fullmatch(r"SCH_ENR_(HI|AM|AS|HP|BL|WH|TR)_[MFX]", c)]
    el = [c for c in d if re.fullmatch(r"SCH_ENR_(LEP|EL)_[MFX]", c)]
    total = sum(num(d[c]).fillna(0) for c in race)
    total = total.where(total >= CRDC_MIN_STUDENTS)   # ratios are meaningless for tiny or misreported totals
    # NCES ID from LEAID + SCHID: the 2015-16 file stores COMBOKEY in scientific notation for some states (e.g. LA)
    nces = d["LEAID"].str.zfill(7) + d["SCHID"].str.zfill(5)
    return pd.DataFrame({"nces_id": nces,
                         "el_share": sum(num(d[c]).fillna(0) for c in el) / total,
                         "counselors": num(d["SCH_FTECOUNSELORS"]) / total * 100})


CRDC_MIN_STUDENTS = 50


def read_edge_poverty(year):
    """EDGE neighborhood poverty for school year ending in `year`: -IPR_EST (higher = poorer)."""
    path = next((US / "edge_neighborhood_poverty").glob(f"EDGE_SIDE*_PUBSCHS{(year - 1) % 100:02d}{year % 100:02d}.zip"))
    with zipfile.ZipFile(path) as z:
        d = pd.read_csv(z.open(next(n for n in z.namelist() if n.lower().endswith(".csv"))),
                        dtype={"NCESSCH": str}, usecols=["NCESSCH", "IPR_EST"], encoding="latin-1")
    return pd.DataFrame({"nces_id": d["NCESSCH"].str.zfill(12), "nbhd_poverty": -num(d["IPR_EST"])})


def read_locations():
    """School latitude and longitude by NCES ID (EDGE geocodes 2021-22, filled from 2018-19)."""
    out = []
    for yy in ["2122", "1819"]:
        with zipfile.ZipFile(US / "nces_edge_locations" / f"EDGE_GEOCODE_PUBLICSCH_{yy}.zip") as z:
            name = next(n for n in z.namelist() if n.lower().endswith(".sas7bdat"))
            d = pd.read_sas(io.BytesIO(z.read(name)), format="sas7bdat", encoding="latin-1")
        d.columns = d.columns.str.upper()
        out.append(pd.DataFrame({"nces_id": d["NCESSCH"].astype(str).str.zfill(12), "lat": d["LAT"], "lon": d["LON"]}))
    return pd.concat(out).drop_duplicates("nces_id")


IPEDS_FALLS = range(2014, 2025)


def read_colleges(year):
    """Public degree-granting 2-year and 4-year colleges open in IPEDS HD for fall `year` (lat, lon, level)."""
    with zipfile.ZipFile(US / "ipeds_hd" / f"HD{year}.zip") as z:
        d = pd.read_csv(z.open(next(n for n in z.namelist() if n.lower().endswith(".csv"))), encoding="latin-1",
                        usecols=["CONTROL", "ICLEVEL", "DEGGRANT", "CYACTIVE", "LATITUDE", "LONGITUD"])
    d = d[(d.CONTROL == 1) & d.ICLEVEL.isin([1, 2]) & (d.DEGGRANT == 1) & (d.CYACTIVE == 1)]
    return d.rename(columns={"LATITUDE": "lat", "LONGITUD": "lon", "ICLEVEL": "level"})[["lat", "lon", "level"]]


def nearest_km(schools, colleges):
    """Great-circle km from each school to the nearest college (haversine)."""
    la1, lo1 = np.radians(schools["lat"].to_numpy())[:, None], np.radians(schools["lon"].to_numpy())[:, None]
    la2, lo2 = np.radians(colleges["lat"].to_numpy())[None, :], np.radians(colleges["lon"].to_numpy())[None, :]
    a = np.sin((la2 - la1) / 2) ** 2 + np.cos(la1) * np.cos(la2) * np.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * np.arcsin(np.sqrt(a)).min(axis=1)


NYC_CRDC_LEA = "3620580"   # CRDC files all NYC schools under the NYC DOE; CCD under 32 geographic districts


def crdc_for(c, ids):
    """CRDC rows keyed to the panel's NCES IDs. NYC schools missing by ID are matched on the
    5-digit school part under NYC_CRDC_LEA (names agree for 99% of matches, checked 2026-11-19)."""
    miss = ids.loc[~ids["nces_id"].isin(c["nces_id"]) & ids["nces_id"].str.startswith("3600"), "nces_id"]
    nyc = c[c["nces_id"].str.startswith(NYC_CRDC_LEA)].assign(k=lambda x: x["nces_id"].str[-5:])
    alias = pd.DataFrame({"nces_id": miss, "k": miss.str[-5:]}).merge(nyc.drop(columns="nces_id"), on="k")
    return pd.concat([c, alias.drop(columns="k")], ignore_index=True).drop_duplicates("nces_id")


def pick_year(available, ref):
    """Newest year <= ref (school year ending), else the oldest available."""
    ok = [y for y in available if y <= ref]
    return max(ok) if ok else min(available)


def external_traits(df):
    """One row per (state, school_id) in the treated panel: federal-file traits from the year
    chosen by pick_year for the state's reference class; writes school_traits.parquet."""
    crdc_years, pov_years = [2016, 2018, 2021, 2022], list(range(2016, 2023))
    crdc = {y: read_crdc(y) for y in crdc_years}
    pov = {y: read_edge_poverty(y) for y in pov_years}
    loc = read_locations()
    rows = []
    for st, g in df[df["treated"]].groupby("state"):
        ref = int(g["reference_class"].iloc[0])
        ids = (g[g["class_year"] <= ref].sort_values("class_year").groupby("school_id")["nces_id"].last()
               .rename("nces_id").reset_index())
        ids["nces_id"] = ids["nces_id"].astype(str).str.zfill(12)
        cy, py = pick_year(crdc_years, ref), pick_year(pov_years, ref)
        t = ids.merge(crdc_for(crdc[cy], ids), on="nces_id", how="left").merge(pov[py], on="nces_id", how="left")
        t = t.merge(loc, on="nces_id", how="left")
        fall = min(max(ref - 1, min(IPEDS_FALLS)), max(IPEDS_FALLS))
        col = read_colleges(fall)
        has = t["lat"].notna()
        for lvl, name in [(2, "dist_2yr"), (1, "dist_4yr")]:
            t.loc[has, name] = nearest_km(t[has], col[col.level == lvl])
        rows.append(t.assign(state=st, crdc_year=cy, poverty_year=py, ipeds_fall=fall))
    out = pd.concat(rows, ignore_index=True).drop(columns=["lat", "lon"])
    out.to_parquet(TRAITS_OUT, index=False)
    print(f"Wrote {TRAITS_OUT.name}: {len(out):,} treated schools; share with each trait: "
          + ", ".join(f"{c} {out[c].notna().mean():.2f}" for c in EXTERNAL))
    return out


def school_traits(d, ext):
    """One row per school: panel traits over its pre-mandate classes in the sample, plus federal traits."""
    pre = d[~d["post"]].groupby("school_id")
    t = pd.DataFrame({k: pre.apply(f) for k, f in TRAITS.items()})
    return t.join(ext.set_index("school_id")[EXTERNAL], how="left")


def versions(dim):
    """Versions of Z run for a trait: binary traits are absolute already, so median only."""
    return ["median"] if dim in BINARY else ["median", "zscore"] + (["absolute"] if dim in ABSOLUTE_UNITS else [])


def group_var(z, dim, version, center=None):
    """Z for the regression: above-median indicator (binary traits: itself), within-state z-score, or
    absolute units from a common center (center: the trait's cross-state center, from common_centers)."""
    if version == "median":
        return z if dim in BINARY else (z > z.median()).astype(float)
    z = z.clip(z.quantile(0.01), z.quantile(0.99))     # winsorized within the state, so outliers do not set the scale
    if version == "absolute":
        return (z - center) / ABSOLUTE_UNITS[dim]
    return (z - z.mean()) / z.std()


def common_centers(traits):
    """Each absolute trait's center: the median school across all states' first-stage samples."""
    allt = pd.concat(traits)
    return {dim: allt[dim].median() for dim in ABSOLUTE_UNITS}


def triple_diff(d, controls, y, zcol):
    """Fit y on D*Post, D*Post*Z, class x Z, controls | school + class; return b, theta and SEs."""
    d = d.assign(trt=d["dose"] * d["post"].astype(float))
    d["trt_z"] = d["trt"] * d[zcol]
    classes = sorted(d["class_year"].unique())[1:]           # first class omitted (school FE absorb Z)
    cz = []
    for c in classes:
        d[f"cz_{c}"] = d[zcol] * (d["class_year"] == c)
        cz.append(f"cz_{c}")
    fml = f"{y} ~ trt + trt_z + " + " + ".join(cz + controls) + " | school_id + class_year"
    fit = pf.feols(fml, data=d, weights="weight", vcov={"CRV1": "school_id"})
    c, s, p = fit.coef(), fit.se(), fit.pvalue()
    return {"beta": c["trt"], "beta_se": s["trt"], "theta": c["trt_z"], "theta_se": s["trt_z"],
            "theta_p": p["trt_z"], "n_obs": int(fit._N)}


def state_samples(df, st):
    """The state's spec sample for each outcome (first stage; reduced form if it exists)."""
    base, d_rf, controls, y = rf.state_sample(df, st, HET_SPEC)
    out = {"fcr": base if len(base) else None, "enroll": d_rf}
    return out, controls


def main():
    df = rf.prepare(pd.read_parquet(rf.PANEL_OUT))
    df["share_hispanic"] = df["share_hispanic"].astype(float)
    ext = external_traits(df)
    rows, pre_rows = [], []
    # First pass: each state's samples and school traits, so the absolute version has a common center.
    states = {}
    for st in [s for s in STUDY_STATES if s not in rf.fs.EXCLUDE_STATES]:
        samples, controls = state_samples(df, st)
        keep = {y: samples[y] for y in OUTCOMES
                if samples[y] is not None and samples[y]["school_id"].nunique() >= 2 * MIN_GROUP}
        states[st] = (keep, controls, {y: school_traits(d, ext[ext["state"] == st]) for y, d in keep.items()})
    centers = common_centers([t["fcr"] for _, _, t in states.values() if "fcr" in t])
    print("Absolute-version centers (median school, all states): "
          + ", ".join(f"{k} {v:.3g}" for k, v in centers.items()))
    for st, (keep, controls, traits_by) in states.items():
        for y, d in keep.items():
            traits = traits_by[y]
            print(f"  {st} {y}: {len(d):,} rows, {len(traits):,} schools ({HET_SPEC})")
            for dim in [*TRAITS, *EXTERNAL]:
                z = traits[dim].dropna()
                if z.nunique() < 2:
                    continue
                for version in versions(dim):
                    zv = group_var(z, dim, version, centers.get(dim)).rename("z")
                    if version == "median" and min((zv == 1).sum(), (zv == 0).sum()) < MIN_GROUP:
                        print(f"    {dim} {version}: fewer than {MIN_GROUP} schools in a group; skipped")
                        continue
                    dd = d.merge(zv, left_on="school_id", right_index=True)   # drops schools without Z
                    r = triple_diff(dd, controls, y, "z")
                    rows.append({"state": st, "outcome": y, "dimension": dim, "version": version, **r,
                                 "beta_high": r["beta"] + r["theta"] if version == "median" else np.nan,
                                 "n_schools": dd["school_id"].nunique(),
                                 "n_high": int((zv == 1).sum()) if version == "median" else np.nan,
                                 "z_median": z.median(), "z_mean": z.mean(), "z_sd": z.std(),
                                 "z_center": centers[dim] if version == "absolute" else np.nan,
                                 "classes": f"{dd['class_year'].min()}-{dd['class_year'].max()}"})
                    print(f"    {dim} {version}: {len(d['school_id'].unique()):,} -> {dd['school_id'].nunique():,} "
                          f"schools with Z; theta {r['theta']:.3f} (SE {r['theta_se']:.3f})")
                    if version == "median":
                        pre_rows += group_pretrends(df, st, d, controls, y, zv, dim)
    out = pd.DataFrame(rows)
    out.to_csv(OUT, index=False)
    pre = pd.DataFrame(pre_rows)
    pre.to_csv(OUT_PRE, index=False)
    print(f"\nWrote {OUT.name} ({len(out)} rows) and {OUT_PRE.name} ({len(pre)} rows)")
    print(out.pivot_table(index=["outcome", "dimension", "version"], columns="state", values="theta").round(3).to_string())


def group_pretrends(df, st, d, controls, y, zv, dim):
    """Step 11's event study on each Z group's schools (all their classes); pre_no_dose p per group."""
    out = []
    panel = rf.fs.spec_panel(df[df["state"] == st], HET_SPEC)
    for grp in [0, 1]:
        schools = set(zv.index[zv == grp])
        e = es.es_sample(panel, schools, controls, y)
        res = es.event_study(e, controls, y) if len(e) else None
        if res is None:
            continue
        t = res[1].set_index("test")
        out.append({"state": st, "outcome": y, "dimension": dim, "group": "high" if grp else "low",
                    "n_schools": len(schools), "pre_no_dose_classes": t.loc["pre_no_dose", "classes"],
                    "pre_no_dose_p": t.loc["pre_no_dose", "p"], "pre_all_p": t.loc["pre_all", "p"]})
    return out


if __name__ == "__main__":
    main()
