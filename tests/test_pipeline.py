"""Tests for the full pipeline, grouped by script: config, 01-07.

Tests that read a derived file are skipped until the script that writes it has run.
"""

import importlib.util
import re
import sys
from io import StringIO
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest

# Make code/ importable so tests can `import config` like the scripts do.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "code"))

from config import DERIVED, OUTPUT, RAW, ROOT, STUDY_STATES  # noqa: E402
import sources  # noqa: E402


def load(name, script):
    """Load a pipeline script as a module (script names start with a digit, so load by path)."""
    spec = importlib.util.spec_from_file_location(name, ROOT / "code" / script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def needs(path, script):
    """Skip a test until `script` has written `path`."""
    return pytest.mark.skipif(not path.exists(), reason=f"run code/{script} first")


def sql_list(values):
    """Format values as a SQL list of string literals, e.g. ['a', 'b'] -> 'a', 'b'."""
    return ", ".join(f"'{v}'" for v in values)


def query(sql, **views):
    """Create one view per name=parquet path, run sql, and return the first value."""
    con = duckdb.connect()
    for name, path in views.items():
        con.execute(f"CREATE VIEW {name} AS SELECT * FROM read_parquet('{path.as_posix()}')")
    return con.execute(sql).fetchone()[0]


clean_fsa = load("clean_fsa", "01_clean_fsa.py")
link_fsa = load("link_fsa", "02_link_fsa_codes.py")
school_panel = load("school_panel", "03_build_fsa_school_panel.py")
ccd_panel = load("ccd_panel", "04_build_ccd_school_panel.py")
analysis_panel = load("analysis_panel", "05_build_analysis_panel.py")
first_stage = load("first_stage", "06_first_stage.py")
state_outcomes = load("state_outcomes", "07_build_state_outcomes.py")
reduced_form = load("reduced_form", "08_reduced_form.py")
import state_files  # noqa: E402


# --- code/config.py: shared paths -------------------------------------------

class TestConfig:
    def test_root_is_repo_root(self):
        """ROOT is the directory that holds pyproject.toml."""
        assert (ROOT / "pyproject.toml").is_file()

    def test_paths_are_inside_root(self):
        """RAW, DERIVED, and OUTPUT all live under ROOT."""
        for path in (RAW, DERIVED, OUTPUT):
            assert path.is_relative_to(ROOT)


# --- code/sources.py: source-list helpers and the catalog (no network) -------

class TestSources:
    def test_year_label(self):
        """The first year or year range in a filename becomes the label."""
        assert sources.year_label("2012-2017-state-lea-school-act-summary.xlsx") == "2012-2017"
        assert sources.year_label("act-scores---class-of-2014.xlsx") == "2014"
        assert sources.year_label("24-25_gradrate.zip") == "24-25"
        assert sources.year_label("Agencies.csv") == ""

    def test_local_name(self):
        """Local names drop the query, unquote, and replace spaces."""
        url = "https://x.gov/docs/graduates%20public%20by%20school%202024-25.xlsx?language_id=1"
        assert sources.local_name(url) == "graduates_public_by_school_2024-25.xlsx"

    def test_page_links_filters_by_filename(self):
        """page_links keeps matching links once, made absolute, without the query."""
        html = ('<a href="/f/a-2019.xlsx?v=1">a</a> <a href="/f/a-2019.xlsx?v=2">dup</a>'
                '<a href="b.pdf">b</a> <a href="https://y.org/c-2020.xlsx">c</a>')
        assert sources.page_links("https://x.gov/p/", r"\.xlsx$", html=html) == [
            "https://x.gov/f/a-2019.xlsx", "https://y.org/c-2020.xlsx"]

    def test_colorado_patterns_keep_school_workbooks(self):
        """CO patterns (matched on served filenames) keep the school-level graduation and
        matriculation workbooks and skip trend, school-type, still-enrolled, and summary files."""
        grad = ["2018-2019_STATE-LEA-SCH_GraduationCompletion_DataReleaseWorkbook.xlsx",
                "2022-2023_GraduationandCompletion_CombinedRelease_PrivacyApplied.xlsx",
                "2023-2024_GraduationCompletionRates_StateDistrictSchool_PRIVACYAPPLIED.xlsx",
                "2024-2025_Graduation-CompletionRates_PRIVACY-APPLIED.xlsx"]
        skip = ["2024-2025_Graduation-Completion_State_Trends.xlsx",
                "2024-2025_Graduation-Completion_STATE_District-School-Types.xlsx",
                "2022-2023_GraduationCompletion_STATE_Summary.docx",
                "AYG_2025_4-year_StillEnrolledRates_PRIVACY-APPLIED.xlsx"]
        assert all(re.search(sources.CO_GRAD, n, re.I) for n in grad)
        assert not any(re.search(sources.CO_GRAD, n, re.I) for n in skip)
        assert re.search(sources.CO_MATRIC, "2023MatriculationRatesbyStateDistrictSchool.xlsx", re.I)
        assert re.search(sources.CO_MATRIC, "2025_Matriculation-StateDistrictSchool_forSBErelease.xlsx", re.I)

    def test_check_flags_changed_or_missing_manual_exports(self, tmp_path):
        """--check passes an unchanged manual export and flags one that changed or is missing."""
        download = load("download", "00_download_raw_data.py")
        f = tmp_path / "export.xlsx"
        f.write_bytes(b"PK\x03\x04original")
        row = {"kind": "data", "status": "manual", "sha256": download.sha256(f)}
        assert download.check_existing({str(f): row}) == []
        f.write_bytes(b"PK\x03\x04edited")
        assert download.check_existing({str(f): row})[0][1].startswith("manual export changed")
        f.unlink()
        assert download.check_existing({str(f): row})[0][1] == "manual export missing"

    def test_review_parsing_helpers(self):
        """State-file values: bounds become their bound and are flagged; codes become
        NaN; school-year labels give the spring class; LA site codes may be alphanumeric."""
        review = state_files
        assert [review.value(v) for v in [">99", ">= 99", "≤1", "45.2%", "1,234"]] == [99, 99, 1, 45.2, 1234]
        assert all(pd.isna(review.value(v)) for v in ["~", "NR", "n/a", ""])
        assert review.CENSORED.match(">= 99") and not review.CENSORED.match("99")
        assert review.class_of("2015-2016") == review.class_of("2015-16") == 2016
        assert all(review.LA_SITE.fullmatch(c) for c in ["001005", "WBB001", "3A1001"])
        assert not review.LA_SITE.fullmatch("Parish")

    def test_prune_drops_rows_of_deleted_files_only(self, tmp_path, monkeypatch):
        """--prune removes manifest rows whose file is gone, keeps present files and
        manual exports (a missing manual export is an error for --check instead)."""
        download = load("download", "00_download_raw_data.py")
        monkeypatch.setattr(download, "save_manifest", lambda rows: None)
        kept = tmp_path / "kept.xlsx"
        kept.write_bytes(b"PK\x03\x04x")
        manifest = {str(kept): {"status": "downloaded"}, str(tmp_path / "gone.xlsx"): {"status": "downloaded"},
                    str(tmp_path / "manual.xlsx"): {"status": "manual"}}
        download.prune(manifest)
        assert set(manifest) == {str(kept), str(tmp_path / "manual.xlsx")}

    def test_catalog_covers_every_study_state(self):
        """Every study state has at least one catalog row, and each row has every field."""
        assert set(STUDY_STATES) <= {row[0] for row in sources.CATALOG}
        assert all(len(row) == len(sources.CATALOG_FIELDS) for row in sources.CATALOG)

    def test_content_check_catches_error_pages(self, tmp_path):
        """The download check rejects HTML saved as data and accepts real signatures."""
        download = load("download", "00_download_raw_data.py")
        cases = {"a.xlsx": b"<!DOCTYPE html><html>", "b.txt": b"  <html><body>captcha",
                 "c.pdf": b"", "d.xlsx": b"PK\x03\x04rest", "e.csv": b"school,grads\n1,2",
                 "f.xls": b"\xd0\xcf\x11\xe0rest"}
        for name, head in cases.items():
            (tmp_path / name).write_bytes(head)
        bad = {n for n in cases if download.content_problem(tmp_path / n)}
        assert bad == {"a.xlsx", "b.txt", "c.pdf"}

    def test_catalog_source_ids_are_registered(self):
        """A catalog row marked scripted or partial names a source_id some group downloads
        (checked against the static parts of the registry to avoid network calls)."""
        registry = Path(sources.__file__).read_text()
        for state, _, _, source_id, _, _, status, _ in sources.CATALOG:
            if status in ("scripted", "partial"):
                assert source_id and f'"{source_id}"' in registry, (state, source_id)


# --- code/01_clean_fsa.py: parsing helpers and the derived FSA panel ---------

class TestCleanFsa:
    needs_panel = needs(clean_fsa.OUT, "01_clean_fsa.py")

    @staticmethod
    def q(sql):
        """Query the derived panel as view p."""
        return query(sql, p=clean_fsa.OUT)

    def test_parse_count(self):
        """Plain counts parse to int, "<5" is suppressed, blanks are missing."""
        assert clean_fsa.parse_count(" 17") == (17, False)
        assert clean_fsa.parse_count("<5") == (None, True)
        assert clean_fsa.parse_count(float("nan")) == (None, False)
        with pytest.raises(ValueError):
            clean_fsa.parse_count("n/a")

    def test_find_columns(self):
        """Fixed and running-count headers are told apart by their period label."""
        cols = clean_fsa.find_columns([
            "Name",
            "Applications\nComplete\nJun  2018",
            "Applications\nSubmitted\nDec  2018",
            "Applications\nComplete\nJun30  2026",
            "Applications\nSubmitted\nDec31  2019",
        ])
        assert sorted(cols.values()) == [
            ("completed", "jun", 2018), ("completed", "jun30", 2026),
            ("submitted", "dec", 2018), ("submitted", "dec31", 2019),
        ]

    @needs_panel
    def test_one_row_per_file_row_and_class(self):
        """Each row of a source file appears at most once per class."""
        assert self.q("SELECT count(*) - count(DISTINCT (class_year, source_file, row_in_file)) FROM p") == 0

    @needs_panel
    def test_each_class_from_one_file(self):
        """Every class comes from exactly one source file."""
        assert self.q("SELECT max(n) FROM (SELECT count(DISTINCT source_file) n FROM p GROUP BY class_year)") == 1

    @needs_panel
    def test_classes_are_contiguous_from_2015(self):
        """Classes run without gaps from 2015 to the newest."""
        years = [r[0] for r in duckdb.sql(
            f"SELECT DISTINCT class_year FROM read_parquet('{clean_fsa.OUT.as_posix()}') ORDER BY 1").fetchall()]
        assert years[0] == 2015
        assert years == list(range(years[0], years[-1] + 1))

    @needs_panel
    def test_final_class_comes_from_a_later_file(self):
        """Fixed counts for class Y come from a file dated after June of Y."""
        assert self.q("SELECT count(*) FROM p WHERE kind = 'final' "
                      "AND snapshot_date <= make_date(class_year, 6, 30)") == 0

    @needs_panel
    def test_only_newest_class_is_preliminary(self):
        """At most one class is preliminary, and it is the newest class."""
        assert self.q("SELECT count(DISTINCT class_year) FROM p WHERE kind = 'preliminary'") <= 1
        assert self.q("SELECT count(*) FROM p WHERE kind = 'preliminary' "
                      "AND class_year < (SELECT max(class_year) FROM p)") == 0

    @needs_panel
    def test_completed_never_exceeds_submitted(self):
        """Completed applications are a subset of submitted applications."""
        assert self.q("SELECT count(*) FROM p WHERE completed_jun > submitted_jun "
                      "OR completed_dec > submitted_dec") == 0

    @needs_panel
    def test_suppressed_cells_are_missing(self):
        """A "<5" flag always goes with a missing count."""
        assert self.q("SELECT count(*) FROM p WHERE completed_jun_lt5 AND completed_jun IS NOT NULL") == 0
        assert self.q("SELECT count(*) FROM p WHERE submitted_jun_lt5 AND submitted_jun IS NOT NULL") == 0

    @needs_panel
    def test_no_placeholder_school_codes(self):
        """All-zero placeholder codes have been set to missing."""
        assert self.q("SELECT count(*) FROM p WHERE regexp_full_match(school_code, '0+')") == 0


# --- code/02_link_fsa_codes.py: name normalization and the code crosswalk ----

class TestLinkFsa:
    needs_codes = needs(link_fsa.OUT, "02_link_fsa_codes.py")

    @staticmethod
    def q(sql):
        """Query the crosswalk (view c) and FSA panel (view p)."""
        return query(sql, c=link_fsa.OUT, p=link_fsa.PANEL)

    def test_normalize_spelling_variants(self):
        """Spelling variants seen in FSA files normalize to the same string."""
        n = link_fsa.normalize
        assert n("HOOVER HIGH SCH") == n("HOOVER HIGH SCHOOL")
        assert n("ST. AMANT") == n("ST AMANT") == n("SAINT AMANT")
        assert n("GATEWAY TECH H S") == n("GATEWAY TECHNOLOGY HIGH SCHOOL")
        assert n("AN-NOOR ACADEMY") == n("AN NOOR ACAD")
        assert n(None) is None

    def test_normalize_keeps_words_apart(self):
        """Abbreviations expand only as whole words."""
        assert link_fsa.normalize("STANTON HS") == "STANTON HIGH SCHOOL"
        assert link_fsa.normalize("SCHOLARS ACAD") == "SCHOLARS ACADEMY"

    @needs_codes
    def test_one_row_per_panel_record(self):
        """The crosswalk has exactly one row for every FSA panel record."""
        assert self.q("SELECT count(*) FROM c") == self.q("SELECT count(*) FROM p")
        assert self.q("SELECT count(*) - count(DISTINCT (class_year, source_file, row_in_file)) FROM c") == 0

    @needs_codes
    def test_fsa_codes_are_kept(self):
        """Records that already carry a School Code keep it unchanged."""
        assert self.q("SELECT count(*) FROM c WHERE school_code IS NOT NULL "
                      "AND (link_tier <> 'fsa_code' OR code_linked <> school_code)") == 0

    @needs_codes
    def test_tiers_are_known_and_consistent(self):
        """Every record has a known tier, and only linked tiers carry a code."""
        linked, open_tiers = sql_list(link_fsa.LINKED), sql_list(link_fsa.OPEN_TIERS)
        assert not set(link_fsa.LINKED) & set(link_fsa.OPEN_TIERS)
        assert self.q(f"SELECT count(*) FROM c WHERE link_tier NOT IN ({linked}, {open_tiers})") == 0
        assert self.q(f"SELECT count(*) FROM c WHERE link_tier IN ({open_tiers}) AND code_linked IS NOT NULL") == 0
        assert self.q(f"SELECT count(*) FROM c WHERE link_tier IN ({linked}) AND code_linked IS NULL") == 0

    @needs_codes
    def test_name_only_links_do_not_take_claimed_codes(self):
        """A name-only link never shares its class and code with an exact or normalized link."""
        assert self.q("""
            SELECT count(*) FROM c a JOIN c b USING (class_year, code_linked)
            WHERE a.link_tier = 'name_only' AND b.link_tier IN ('exact', 'normalized')
        """) == 0

    @needs_codes
    def test_ccd_links_only_before_fsa_codes(self):
        """CCD and other-year links are used only for classes before FSA's own codes start."""
        assert self.q("""
            SELECT count(*) FROM c
            WHERE link_tier IN ('ccd_exact', 'ccd_prefix', 'ccd_name_only', 'other_year')
              AND class_year >= (SELECT min(class_year) FROM c WHERE school_code IS NOT NULL)
        """) == 0

    @needs_codes
    def test_ccd_match_recorded(self):
        """Every CCD link records the CCD name it matched, and only CCD links do."""
        assert self.q("SELECT count(*) FROM c WHERE link_tier LIKE 'ccd_%' AND ccd_name IS NULL") == 0
        assert self.q("SELECT count(*) FROM c WHERE link_tier NOT LIKE 'ccd_%' AND ccd_name IS NOT NULL") == 0

    @needs_codes
    def test_late_tier_links_do_not_take_claimed_codes(self):
        """CCD and other-year links never share their class and code with an earlier-tier link."""
        assert self.q("""
            SELECT count(*) FROM c a JOIN c b USING (class_year, code_linked)
            WHERE a.link_tier IN ('ccd_exact', 'ccd_prefix', 'ccd_name_only', 'other_year')
              AND b.link_tier IN ('exact', 'normalized', 'name_only')
        """) == 0

    def test_fuzzy_accepts_network_prefixed_names(self):
        """A charter campus matches its CCD name with the network prefix added."""
        n = link_fsa.normalize
        assert link_fsa.fuzzy_coverage(n("PRITZKER COLLEGE PREP"), n("Noble St Chtr-Pritzker Col Prep"),
                                       n("CHICAGO")) >= link_fsa.FUZZY_COVERAGE

    def test_fuzzy_rejects_known_false_matches(self):
        """Names sharing only a city name, generic words, or a look-alike word do not match."""
        n, cov = link_fsa.normalize, link_fsa.fuzzy_coverage
        cases = [
            ("LAFAYETTE CHRISTIAN ACADEMY", "UPPER LAFAYETTE ACADEMY", "LAFAYETTE"),
            ("MARION ACADEMY", "Francis Marion School", "MARION"),
            ("CENTRAL HIGH SCHOOL - WEST CAMPUS", "Central High East Campus", "FRESNO"),
            ("SNELL COMMUNITY SCHOOL", "County Community", "SAN JOSE"),
            ("VALLEY CHRISTIAN HIGH SCHOOL", "MIDVALLEY ACADEMY - BROWNSVILLE CHARTER H S", "BROWNSVILLE"),
        ]
        for fsa, directory, city in cases:
            assert cov(n(fsa), n(directory), n(city)) < link_fsa.FUZZY_COVERAGE, fsa

    @needs_codes
    def test_directory_links_use_matching_id_type(self):
        """CCD links carry 12-character NCES IDs and PSS links 8-character PSS IDs."""
        assert self.q("SELECT count(*) FROM c WHERE link_tier LIKE 'ccd_%' AND length(code_linked) <> 12") == 0
        assert self.q("SELECT count(*) FROM c WHERE link_tier LIKE 'pss_%' AND length(code_linked) <> 8") == 0

    @needs_codes
    def test_pss_match_recorded(self):
        """Every PSS link records the PSS name it matched, and only PSS links do."""
        assert self.q("SELECT count(*) FROM c WHERE link_tier LIKE 'pss_%' AND pss_name IS NULL") == 0
        assert self.q("SELECT count(*) FROM c WHERE link_tier NOT LIKE 'pss_%' AND pss_name IS NOT NULL") == 0

    @needs_codes
    def test_candidate_codes_only_on_open_records(self):
        """Offered codes are kept only for records that ended up without a code."""
        assert self.q("SELECT count(*) FROM c WHERE candidate_code IS NOT NULL "
                      f"AND link_tier NOT IN ({sql_list(link_fsa.OPEN_TIERS)})") == 0
        assert self.q("SELECT count(*) FROM c WHERE (candidate_code IS NULL) <> (candidate_tier IS NULL)") == 0


# --- code/03_build_fsa_school_panel.py: the school x class FSA panel ---------

class TestFsaSchoolPanel:
    needs_panel = needs(school_panel.OUT, "03_build_fsa_school_panel.py")

    @staticmethod
    def q(sql):
        """Query the school panel (view s) and FSA records (view p)."""
        return query(sql, s=school_panel.OUT, p=school_panel.PANEL)

    def test_sector_from_code_format(self):
        """Codes are classified by format: NCES (12), FSA-only (FN), PSS (8)."""
        assert school_panel.sector("220019700953") == "public"
        assert school_panel.sector("02FN00011") == "no_nces_id"
        assert school_panel.sector("A9101574") == "private"

    @needs_panel
    def test_one_row_per_school_and_class(self):
        """Each school appears at most once per class."""
        assert self.q("SELECT count(*) - count(DISTINCT (school_id, class_year)) FROM s") == 0

    @needs_panel
    def test_completions_kept_from_fsa(self):
        """The panel keeps nearly all of the study states' FSA completions and never adds any."""
        states = sql_list(STUDY_STATES)
        kept = self.q("SELECT sum(completed_jun) FROM s")
        total = self.q(f"SELECT sum(completed_jun) FROM p WHERE state IN ({states})")
        assert kept <= total
        # Records with no code (unlinked, ambiguous, network-level) are left out: ~0.2% of
        # completions as of 2026-10. Falling below 99% means linking got worse.
        assert kept / total > 0.99

    @needs_panel
    def test_completed_never_exceeds_submitted(self):
        """Summed completions never exceed summed submissions."""
        assert self.q("SELECT count(*) FROM s WHERE completed_jun > submitted_jun "
                      "OR completed_dec > submitted_dec") == 0

    @needs_panel
    def test_single_record_suppressed_cells_are_missing(self):
        """For a school with one record, a '<5' flag goes with a missing count."""
        assert self.q("SELECT count(*) FROM s WHERE n_records = 1 "
                      "AND completed_jun_lt5 AND completed_jun IS NOT NULL") == 0

    @needs_panel
    def test_network_records_not_added_to_campuses(self):
        """Network-level records (names ending in SCHOOLS) are never added as duplicate listings."""
        df = school_panel.load_records()
        school_panel.absorb_duplicates(df)
        added = df[df["assign_rule"] == "duplicate_listing"]
        assert not added["name_norm"].str.contains(school_panel.NETWORK, regex=True, na=False).any()

    @needs_panel
    def test_only_study_states(self):
        """The panel holds only the 15 study states."""
        states = sql_list(STUDY_STATES)
        assert self.q(f"SELECT count(*) FROM s WHERE state NOT IN ({states})") == 0

    @needs_panel
    def test_sector_matches_school_id(self):
        """Sector agrees with the school_id format in every row."""
        assert self.q("SELECT count(*) FROM s WHERE (length(school_id) = 12) <> (sector = 'public')") == 0


# --- code/05_build_analysis_panel.py: policy timing (dose, reference, post) --

class TestPolicyTiming:
    needs_timing = needs(analysis_panel.TIMING, "05_build_analysis_panel.py")

    def test_timing_without_partial_rollout(self):
        """Reference is the class before e = 0 and the dose is the two classes before that."""
        t = analysis_panel.timing(2018, pd.NA, 2024, 2015, 2026, 2026)
        assert (t["dose_class_1"], t["dose_class_2"], t["reference_class"]) == (2015, 2016, 2017)
        assert (t["post_first"], t["post_last"], t["n_post_classes"]) == (2018, 2024, 7)

    def test_timing_skips_partial_rollout_class(self):
        """A partial-rollout class is neither the reference nor part of the dose."""
        t = analysis_panel.timing(2024, 2023, pd.NA, 2015, 2026, 2026)
        assert (t["dose_class_1"], t["dose_class_2"], t["reference_class"]) == (2020, 2021, 2022)

    def test_clean_dose_classes_skip_covid_and_2024(self):
        """clean dose: the two newest classes before the reference that are not 2020,
        2021, or 2024; unchanged (not shifted) where the dose classes are already clean."""
        cases = {2022: ((2018, 2019), True), 2023: ((2018, 2019), True), 2024: ((2019, 2022), True),
                 2018: ((2015, 2016), False), 2025: ((2022, 2023), False)}
        for first, (classes, shifted) in cases.items():
            t = analysis_panel.timing(first, pd.NA, pd.NA, 2015, 2026, 2026)
            assert (t["dose_clean_class_1"], t["dose_clean_class_2"]) == classes and t["dose_shifted"] == shifted
            assert not {t["dose_clean_class_1"], t["dose_clean_class_2"]} & (analysis_panel.COVID | analysis_panel.ROLLOUT_2024)

    def test_policy_inputs_are_complete(self):
        """Every study state has one policy row with a first covered class."""
        states = pd.read_csv(analysis_panel.STATES, dtype=str)
        assert sorted(states["state"]) == sorted(STUDY_STATES)
        assert states["first_covered_class"].notna().all()
        co = pd.read_csv(analysis_panel.CO_SCHOOLS, dtype=str)
        assert co["nces_id"].str.fullmatch(r"\d{12}").all()
        assert co["first_covered_class"].notna().all()

    @needs_timing
    def test_one_row_per_unit(self):
        """One statewide row per state except Colorado, which has one row per grantee school."""
        t = pd.read_parquet(analysis_panel.TIMING)
        co = pd.read_csv(analysis_panel.CO_SCHOOLS, dtype=str)
        assert (t["state"] != "CO").sum() == len(set(STUDY_STATES) - {"CO"}) and t.loc[t["state"] != "CO", "school_id"].isna().all()
        assert sorted(t.loc[t["state"] == "CO", "school_id"]) == sorted(co["nces_id"])

    @needs_timing
    def test_dose_and_reference_precede_treatment(self):
        """Dose classes come before the reference class, which comes before e = 0."""
        t = pd.read_parquet(analysis_panel.TIMING)
        assert (t["dose_class_1"] < t["dose_class_2"]).all()
        assert (t["dose_class_2"] < t["reference_class"]).all()
        assert (t["reference_class"] < t["first_covered_class"]).all()


# --- code/04_build_ccd_school_panel.py: the school x year CCD panel ----------

class TestCcdSchoolPanel:
    needs_panel = needs(ccd_panel.OUT, "04_build_ccd_school_panel.py")

    @staticmethod
    def q(sql):
        """Query the CCD panel as view c."""
        return query(sql, c=ccd_panel.OUT)

    def test_grade_count(self):
        """Grade spans count both ends, with PK and KG as grades."""
        assert ccd_panel.grade_count("09", "12") == 4
        assert ccd_panel.grade_count("PK", "12") == 14
        assert ccd_panel.grade_count("KG", "05") == 6
        assert ccd_panel.grade_count("M", "12") is ccd_panel.pd.NA

    def test_negative_codes_become_missing(self):
        """CCD's negative codes (missing, not applicable, suppressed) are not counts."""
        s = ccd_panel.num(ccd_panel.pd.Series(["12", "-1", "-2", "-9", "0"]))
        assert s.isna().tolist() == [False, True, True, True, False]

    @needs_panel
    def test_one_row_per_school_and_year(self):
        """Each school appears at most once per class year."""
        assert self.q("SELECT count(*) - count(DISTINCT (school_id, class_year)) FROM c") == 0

    @needs_panel
    def test_only_study_states_and_years(self):
        """The panel holds the 15 study states and class years FIRST_YEAR-LAST_YEAR."""
        states = sql_list(STUDY_STATES)
        assert self.q(f"SELECT count(*) FROM c WHERE state NOT IN ({states})") == 0
        assert self.q("SELECT min(class_year) FROM c") == ccd_panel.FIRST_YEAR
        assert self.q("SELECT max(class_year) FROM c") == ccd_panel.LAST_YEAR

    @needs_panel
    def test_counts_are_consistent(self):
        """Grade 12 and race counts never exceed total enrollment; FRL parts never exceed the total."""
        assert self.q("SELECT count(*) FROM c WHERE enroll_g12 > enroll_total") == 0
        assert self.q("SELECT count(*) FROM c WHERE race_white + race_black + race_hispanic > enroll_total") == 0
        assert self.q("SELECT count(*) FROM c WHERE frl_free + frl_reduced > frl_total") == 0

    @needs_panel
    def test_illinois_frl_gap_filled(self):
        """Illinois's 2020-21 FRL (missing in CCD) is filled from ISBE's low-income count, which
        equals CCD FRL in the adjacent years; FRL is filled nowhere else."""
        assert self.q("SELECT count(*) FROM c WHERE frl_source = 'isbe_low_income' "
                      "AND NOT (state = 'IL' AND class_year = 2021)") == 0
        assert self.q("SELECT count(*) FROM c WHERE state = 'IL' AND class_year = 2021 AND enroll_g12 > 0 "
                      "AND frl_source = 'isbe_low_income'") > 600
        assert self.q("SELECT count(*) FROM c WHERE (frl_total IS NULL) <> (frl_source IS NULL)") == 0
        ccd = pd.read_parquet(ccd_panel.OUT, columns=["state", "class_year", "st_schid", "frl_total", "enroll_total", "enroll_g12"]
                              ).query("state == 'IL' and class_year == 2020 and enroll_g12 > 0 and enroll_total > 0")
        ccd = ccd.assign(ccd=ccd["frl_total"].astype(float) / ccd["enroll_total"].astype(float))
        isbe = state_files.il_low_income(2020).set_index("code")["pct_low_income"]
        both = ccd.assign(isbe=ccd["st_schid"].str.extract(r"([^-]+)$")[0].map(state_files.il_code).map(isbe)).dropna()
        assert len(both) > 600 and (both["isbe"] - both["ccd"]).abs().median() < 0.005

    @needs_panel
    def test_school_types_standardized(self):
        """Every CCD school type maps to a standard label."""
        assert self.q("SELECT count(*) FROM c WHERE school_type IS NOT NULL AND school_type_std IS NULL") == 0

    needs_g9 = needs(ccd_panel.G9_OUT, "04_build_ccd_school_panel.py")

    @needs_g9
    def test_grade9_one_row_per_school_and_year(self):
        """Grade-9 counts have at most one row per school and class year, from G9_FIRST_YEAR to LAST_YEAR."""
        q = lambda sql: query(sql, g=ccd_panel.G9_OUT)  # noqa: E731
        assert q("SELECT count(*) - count(DISTINCT (school_id, class_year)) FROM g") == 0
        assert q("SELECT min(class_year) FROM g") == ccd_panel.G9_FIRST_YEAR
        assert q("SELECT max(class_year) FROM g") == ccd_panel.LAST_YEAR
        assert q("SELECT count(*) FROM g WHERE enroll_g09 < 0") == 0

    @needs_g9
    @needs_panel
    def test_grade9_matches_panel_from_2015(self):
        """From 2014-15 on, grade-9 counts are exactly the CCD panel's enroll_g09."""
        assert query("""
            SELECT count(*) FROM c FULL JOIN (SELECT * FROM g WHERE class_year >= 2015) g2 USING (school_id, class_year)
            WHERE c.enroll_g09 IS DISTINCT FROM g2.enroll_g09
        """, c=ccd_panel.OUT, g=ccd_panel.G9_OUT) == 0

    @needs_g9
    def test_grade9_early_years_are_present(self):
        """Each early school year (2011-12 to 2013-14) has thousands of schools with ninth graders."""
        n = query(f"SELECT min(n) FROM (SELECT class_year, count(*) FILTER (WHERE enroll_g09 > 0) AS n FROM g "
                  f"WHERE class_year < {ccd_panel.FIRST_YEAR} GROUP BY class_year)", g=ccd_panel.G9_OUT)
        assert n > 5000


# --- code/05_build_analysis_panel.py: the first-stage analysis panel ---------

class TestAnalysisPanel:
    needs_panel = needs(analysis_panel.OUT, "05_build_analysis_panel.py")

    @staticmethod
    def q(sql):
        """Query the analysis panel as view a."""
        return query(sql, a=analysis_panel.OUT)

    @needs_panel
    def test_one_row_per_school_and_class(self):
        """Each school appears at most once per class."""
        assert self.q("SELECT count(*) - count(DISTINCT (school_id, class_year)) FROM a") == 0

    @needs_panel
    def test_fcr_between_zero_and_one(self):
        """The completion rate is capped at 1 and never negative."""
        assert self.q("SELECT count(*) FROM a WHERE fcr < 0 OR fcr > 1") == 0

    @needs_panel
    def test_cohort9_is_grade9_three_years_earlier(self):
        """cohort9 equals the school's grade-9 count three class years earlier, and exists from the class of 2015."""
        assert query("""
            SELECT count(*) FROM a LEFT JOIN g ON g.school_id = a.school_id AND g.class_year = a.class_year - 3
            WHERE a.cohort9 IS DISTINCT FROM g.enroll_g09
        """, a=analysis_panel.OUT, g=analysis_panel.GRADE9) == 0
        assert self.q("SELECT avg((cohort9 IS NOT NULL)::int) FROM a WHERE class_year = 2015") > 0.8

    @needs_panel
    def test_dose_is_one_minus_mean_dose_fcr(self):
        """Dose equals 1 minus the mean completion rate over the two dose classes."""
        assert self.q("""
            WITH d AS (SELECT school_id, any_value(dose) AS dose,
                              avg(fcr) FILTER (WHERE class_year IN (dose_class_1, dose_class_2)) AS m
                       FROM a WHERE dose IS NOT NULL GROUP BY school_id)
            SELECT count(*) FROM d WHERE abs(dose - (1 - m)) > 1e-9
        """) == 0

    @needs_panel
    def test_louisiana_window_is_2015_to_2019(self):
        """Louisiana's estimation window is e = -3 ... +1, i.e. 2015-2019 (FSA starts in 2015)."""
        assert self.q("SELECT min(class_year) FROM a WHERE state = 'LA' AND in_window") == 2015
        assert self.q("SELECT max(class_year) FROM a WHERE state = 'LA' AND in_window") == 2019

    @needs_panel
    def test_common_window_is_e_minus3_to_0(self):
        """The common window (pooling input) is e = -3 ... 0 for every balanced school with post
        classes: four classes ending at the first covered class (Louisiana 2015-2018). Schools
        missing a class fail the balance screen; CT and PA have no post class yet; a partial-rollout
        class is skipped (Colorado's Westminster schools), so those schools are checked without it."""
        bad = self.q("""
            SELECT count(*) FROM (
                SELECT school_id, min(class_year) lo, max(class_year) hi, count(*) n, any_value(first_covered_class) f,
                       any_value(partial_rollout_class) pr
                FROM a WHERE in_window_common AND f_balanced_common AND n_post_classes > 0 GROUP BY school_id)
            WHERE lo <> f - 3 OR hi <> f OR n <> 4 - (pr IS NOT NULL AND pr BETWEEN f - 3 AND f)::INT""")
        assert bad == 0
        assert self.q("SELECT min(class_year) FROM a WHERE state = 'LA' AND in_window_common") == 2015
        assert self.q("SELECT max(class_year) FROM a WHERE state = 'LA' AND in_window_common") == 2018

    @needs_panel
    def test_balanced_schools_have_every_window_class(self):
        """A balanced school has a completion rate in every class its window needs."""
        assert self.q("""
            SELECT count(*) FROM (
                SELECT school_id, any_value(window_classes_needed) AS need,
                       count(*) FILTER (WHERE in_window AND fcr IS NOT NULL) AS have
                FROM a WHERE f_balanced GROUP BY school_id) WHERE have <> need
        """) == 0
        assert self.q("""
            SELECT count(*) FROM (
                SELECT school_id, any_value(window_classes_needed_common) AS need,
                       count(*) FILTER (WHERE in_window_common AND fcr IS NOT NULL) AS have
                FROM a WHERE f_balanced_common GROUP BY school_id) WHERE have <> need
        """) == 0

    @needs_panel
    def test_post_only_for_treated_schools(self):
        """Untreated rows (non-grantee Colorado schools) are never post-mandate."""
        assert self.q("SELECT count(*) FROM a WHERE post AND NOT treated") == 0


# --- code/06_first_stage.py: first-stage sample and output -------------------

class TestSeniorShareScreen:
    def test_senior_heavy_rule(self):
        """Flagged only when the lowest grade is 9 or below and seniors exceed 75% of grades 9-12."""
        d = pd.DataFrame({"gslo": ["09", "11", "KG", "09", "09"],
                          "enroll_g09": [1, 0, 30, 25, 0], "enroll_g10": [0, 0, 30, 25, 0],
                          "enroll_g11": [2, 100, 30, 25, 0], "enroll_g12": [500, 100, 30, 25, 0]})
        assert analysis_panel.senior_heavy(d).tolist() == [True, False, False, False, False]


class TestFirstStage:
    needs_results = needs(first_stage.OUT, "06_first_stage.py")

    @staticmethod
    def toy_panel():
        """Two schools in the window; school B is missing a control in one class."""
        rows = []
        for sid in ("A", "B"):
            for y, post in ((2016, False), (2017, False), (2018, True)):
                rows.append({"school_id": sid, "class_year": y, "post": post, "treated": True,
                             "n_post_classes": 1, "in_window": True, "fcr": 0.5, "weight": 100.0,
                             "dose": 0.4, "x": 1.0, "f_ok": True})
        df = pd.DataFrame(rows)
        df.loc[(df["school_id"] == "B") & (df["class_year"] == 2017), "x"] = None
        return df

    def test_sample_drops_schools_with_any_missing_control(self):
        """A school missing a control in any window class is dropped entirely (Deneault)."""
        d = first_stage.sample(self.toy_panel(), ["f_ok"], ["x"])
        assert set(d["school_id"]) == {"A"} and len(d) == 3

    def test_colorado_left_out(self):
        """Colorado is excluded until its design is decided."""
        assert "CO" in first_stage.EXCLUDE_STATES

    def test_common_window_spec(self):
        """common_window uses the common window's rows and screens and main's controls;
        NO_FRL_STATES drop the FRL share in every spec that has it."""
        df = self.toy_panel().assign(in_window_common=[False, True, True] * 2)
        assert first_stage.spec_panel(df, "common_window")["in_window"].tolist() == [False, True, True] * 2
        screens, controls = first_stage.SPECS["common_window"]
        assert {"f_balanced_common", "f_senior_share_ok_common"} <= set(screens)
        assert not {"f_balanced", "f_senior_share_ok"} & set(screens)
        assert controls == first_stage.SPECS["main"][1]
        saved = first_stage.NO_FRL_STATES
        try:
            first_stage.NO_FRL_STATES = {"XX"}   # rule checked on a placeholder state (none listed now)
            for spec in first_stage.FRL_SPECS:
                assert "share_frl" not in first_stage.spec_controls(spec, "XX")
                assert "share_frl" in first_stage.spec_controls(spec, "TX")
        finally:
            first_stage.NO_FRL_STATES = saved

    @needs_results
    def test_common_window_runs_in_every_main_state(self):
        """Every state with a main first stage has a common-window estimate (the pooling input)."""
        out = pd.read_csv(first_stage.OUT)
        assert set(out.query("spec == 'common_window'")["state"]) == set(out.query("spec == 'main'")["state"])

    def test_maryland_left_out(self):
        """Maryland has no FAFSA requirement (county boards' support duty only), so it is
        excluded, and its policy input still says so."""
        assert "MD" in first_stage.EXCLUDE_STATES
        pol = pd.read_csv(ROOT / "data" / "policy" / "state_mandates.csv").set_index("state")
        assert pol.loc["MD", "policy_type"] == "lea_support_duty"
        assert pol.loc["MD", "graduation_consequence"] == "none"

    @needs_results
    def test_results_cover_louisiana_specs(self):
        """Louisiana has the main, FRL-control, Deneault-screen, and common-window estimates."""
        out = pd.read_csv(first_stage.OUT)
        assert set(out.loc[out["state"] == "LA", "spec"]) == {"main", "frl", "deneault", "common_window"}
        assert out["se"].gt(0).all() and "CO" not in set(out["state"])


# --- code/state_files.py, code/07_build_state_outcomes.py: state outcomes -----


class TestStateOutcomes:
    needs_outcomes = needs(state_outcomes.OUT, "07_build_state_outcomes.py")

    def test_bound_and_midpoint(self):
        """Bounds keep their direction; Deneault's coding puts them at the midpoint
        of the bounded range (>99 -> 99.5, <1 -> 0.5, >95 -> 97.5, <5 -> 2.5)."""
        cells = [">99", ">= 99", "≥95", "<1", "≤5", "57.3", "~"]
        assert [state_files.bound(c) for c in cells] == [">", ">", ">", "<", "<", "", ""]
        v = pd.Series([state_files.value(c) for c in cells])
        b = pd.Series([state_files.bound(c) for c in cells])
        assert state_files.midpoint(v, b).tolist()[:6] == [99.5, 99.5, 97.5, 0.5, 2.5, 57.3]

    def test_link_uses_same_year_then_any_year_then_alias(self):
        """A code matches CCD in the same year first, then the same code in another
        year; an alias maps a state code to the CCD code of the same school."""
        ccd = pd.DataFrame({"state": "LA", "class_year": [2016, 2018, 2018],
                            "code": ["111111", "222222", "333333"], "school_id": ["A", "B", "C"]})
        rows = pd.DataFrame({"class_year": [2016, 2017, 2017, 2017],
                             "code": ["111111", "222222", "999999", "444444"]})
        m = state_files.link("LA", rows, ccd, {"444444": "333333"})
        assert m["school_id"].tolist()[:2] == ["A", "B"] and pd.isna(m["school_id"][2])
        assert m["school_id"][3] == "C"
        assert m["link"].tolist() == ["same_year", "any_year", "", "any_year"]

    def test_illinois_codes_and_classes(self):
        """RCDTS (15 digits, with or without dashes) and CCD's 13-digit form agree;
        report card year Y holds the postsecondary enrollment of class Y-2."""
        assert state_files.il_code("010010010260001") == state_files.il_code("0100100100001") == "0100100100001"
        assert state_files.il_code("01-001-0010-26-0001") == "0100100100001"
        # letters in charter and district codes are kept, so ISBE and CCD codes still match
        assert state_files.il_code("07016901025001C") == state_files.il_code("070169010001C") == "070169010001C"
        assert state_files.il_code("11012004C260001") == state_files.il_code("11012004C0001") == "11012004C0001"
        years = state_files.il_report_years()
        assert set(state_files.IL_CLASS_OF) == set(years) and years[0] == 2015
        assert years == list(range(2015, years[-1] + 1))      # no report card year missing
        assert all(state_files.IL_CLASS_OF[y] == y - 2 for y in years) and state_files.IL_CLASS_OF[2024] == 2022

    def test_new_hampshire_code(self):
        """CCD's 14-digit NH ID ends in the 5-digit school number used by NH DOE."""
        assert state_files.nh_code("NH-041-52504104128555") == state_files.nh_code("28555") == "28555"
        assert state_files.NH_CLASS_OF[2024] == 2024

    def test_alabama_key(self):
        """Alabama schools are keyed by system and school code (the school code alone
        repeats across systems); CCD 2014-15 has no system, so no key."""
        assert state_files.al_ccd_key("AL-101-0010") == state_files.al_ccd_key("101-0010") == "101-0010"
        assert state_files.al_ccd_key("0020") is None

    def test_maryland_name_keys(self):
        """Maryland's MLDS (system, name) and CCD (district, name) give one key; the
        SEED School maps from Baltimore City (MLDS) to its own district (CCD)."""
        assert state_files.md_school_key("Allegany", "Allegany High") == \
            state_files.md_school_key("Allegany County Public Schools", "ALLEGANY HIGH")
        assert state_files.md_district("Baltimore County Public Schools") == "BALTIMORE COUNTY"
        assert state_files.md_district("SEED School of Maryland") == "MARYLAND STATE"
        assert state_files.MD_ALIASES[state_files.md_school_key("Baltimore City", "The SEED School of Maryland")] == \
            state_files.md_school_key("SEED School of Maryland", "THE SEED SCHOOL OF MARYLAND")

    def test_texas_campus_rows_add_up(self):
        """THECB: enrolled + not found + not trackable = total graduates for every
        campus; campus IDs are 9 digits (leading zeros restored for 2024)."""
        d = state_files.tx_thecb_enrollment()
        assert (d["enrolled"] + d["not_found"] + d["not_trackable"] == d["graduates"]).all()
        assert d["code"].str.fullmatch(r"\d{9}").all() and not d.duplicated(["class_year", "code"]).any()

    def test_nebraska_ccpe_codes(self):
        """CCPE rows get the CCD code of the same school by district + name: an exact
        name wins over shared name words (Fremont Senior High vs. Fremont Learning
        Center, 2019), 'McCook' = 'MC COOK', and a district's only high school is
        used only where CCPE lists one school (not Cozad's alternative center)."""
        ccd = pd.DataFrame({"state": "NE", "class_year": 2019, "gshi": "12",
                            "code": ["270001001", "270001004", "730017001", "240011001"],
                            "name": ["FREMONT SENIOR HIGH SCHOOL", "FREMONT LEARNING CENTER",
                                     "MC COOK SENIOR HIGH SCHOOL", "COZAD HIGH SCHOOL"]})
        rows = pd.DataFrame({"class_year": 2019, "dist": ["270001", "730017", "240011", "240011"],
                             "School Name": ["Fremont Senior High School", "McCook Senior High School",
                                             "Cozad High School", "Cozad Alternative Ed Center"]})
        rows["exact"], rows["words"] = state_files.ne_name_keys(rows["School Name"])
        code, how = state_files.ne_ccpe_codes(rows, ccd)
        assert code.tolist() == ["270001001", "730017001", "240011001", "NAME:240011:Cozad Alternative Ed Center"]
        assert how.tolist() == ["exact_same_year", "words_same_year", "exact_same_year", ""]

    def test_oklahoma_key_and_names(self):
        """CCD's Oklahoma ST_SCHID forms give one county-district-site key; a CCD
        school renumbered later (charter moving district) matches an earlier class
        by the CCD year nearest it, and 'EDMOND MEMORIAL HS' matches district
        EDMOND's 'MEMORIAL HS' only through district + name."""
        assert {state_files.ok_ccd_key(x) for x in
                ["01-I025-705", "01-I025-01-I025-705", "OK-01-I025-01-I025-705"]} == {"01-I025-705"}
        c = pd.DataFrame({"cc": "55", "class_year": [2015, 2022], "code": ["55-E008-978", "55-E030-978"],
                          "name": "HARDING CHARTER PREPARATORY HS"})
        c["exact"], c["words"] = state_files.name_keys(c["name"])
        d = pd.DataFrame({"cc": "55", "class_year": [2013, 2024], "name": "HARDING CHARTER PREPARATORY HS"})
        d["exact"], d["words"] = state_files.name_keys(d["name"])
        assert state_files.name_codes(d, c, "cc")[0].tolist() == ["55-E008-978", "55-E030-978"]

    @needs_outcomes
    def test_oklahoma_outcomes(self):
        """Oklahoma, classes 2013-2024: school rows add up to each file's statewide
        graduates (class 2019: 45,014; 2024: 45,637); fall <= year <= graduates;
        out-of-state counts only from class 2023; no CCD school twice in a class."""
        d = pd.read_parquet(state_outcomes.OUT)
        ok = d[d["state"] == "OK"]
        assert set(ok["window"]) == {"ok_year_after_instate"} and ok["class_year"].min() == 2013
        grads = ok.groupby("class_year")["graduates"].sum()
        assert grads[2019] == 45014 and grads[2024] == 45637
        r = ok.dropna(subset=["enrolled"])      # 9 small schools, 2013-2015, have blank counts
        assert (r["enrolled_fall"] <= r["enrolled"]).all() and (r["enrolled"] <= r["graduates"]).all()
        assert set(ok.dropna(subset=["enrolled_outstate"])["class_year"]) == {2023, 2024}
        assert not ok.dropna(subset=["school_id"]).duplicated(["class_year", "school_id"]).any()
        assert ok["school_id"].notna().mean() > 0.99

    def test_new_jersey_key(self):
        """New Jersey CCD key = last two ST_SCHID segments (9-digit CDS); CCD
        2014-15's school-only code gives no key."""
        c = pd.DataFrame({"st_schid": ["NJ-010110-010", "010110-010", "010"]})
        k = state_files.NJ_CCD_KEY(c)
        assert k[:2].tolist() == ["010110010", "010110010"] and pd.isna(k[2])

    @needs_outcomes
    def test_new_jersey_outcomes(self):
        """New Jersey: fall rate classes 2019-2024 and 16-month 2018-2023 (lower
        bounds, 0-100); 9-digit CDS codes; every row links; graduates from the
        adjusted cohort graduation files (classes 2020-2025)."""
        d = pd.read_parquet(state_outcomes.OUT)
        nj = d[d["state"] == "NJ"]
        assert set(nj["window"]) == {"nj_fall"} and nj["code"].str.fullmatch(r"\d{9}").all()
        assert nj.dropna(subset=["pct_enrolled"])["class_year"].min() == 2019
        assert set(nj.dropna(subset=["pct_enrolled"])["class_year"]) >= set(range(2019, 2025))
        assert nj.dropna(subset=["pct_enrolled_16m"])["class_year"].min() == 2018
        assert nj[["pct_enrolled", "pct_enrolled_16m"]].stack().dropna().between(0, 100).all()
        assert nj["school_id"].notna().all()
        assert nj.loc[nj["class_year"] < 2020, "graduates"].isna().all()
        assert nj.loc[nj["class_year"].between(2020, 2025), "graduates"].notna().mean() > 0.95

    @pytest.mark.skipif(not state_files.NJ_ACGR.exists(), reason="run code/00_download_raw_data.py NJ first")
    def test_new_jersey_graduate_counts(self):
        """NJDOE adjusted cohort graduation files: one all-students school row per class
        and CDS code (no district 888 rows), classes 2020-2025, graduates <= cohort,
        and graduates / cohort reproduces the published rate."""
        g = state_files.nj_acgr_graduates()
        assert set(g["class_year"]) >= set(range(2020, 2026)) and not g.duplicated(["class_year", "code"]).any()
        assert g["code"].str.fullmatch(r"\d{9}").all() and not g["code"].str.endswith("888").any()
        both = g.dropna(subset=["graduates", "cohort_count", "grad_rate"])
        assert (both["graduates"] <= both["cohort_count"]).all()
        assert ((both["graduates"] / both["cohort_count"] * 100 - both["grad_rate"]).abs() < 0.1).all()

    @needs_outcomes
    def test_new_york_outcomes(self):
        """New York, classes 2021-2024: school rows only (12-digit BEDS codes, no
        state/county/district rows; class 2024 graduates 174,434); NY public +
        private + out of state = 2-year + 4-year = enrolled; every row links."""
        d = pd.read_parquet(state_outcomes.OUT)
        ny = d[d["state"] == "NY"]
        assert set(ny["window"]) == {"ny_16m_any"} and set(ny["class_year"]) >= {2021, 2022, 2023, 2024}
        assert ny["code"].str.fullmatch(r"\d{12}").all() and not ny["code"].str.endswith("0000").any()
        assert "111111111111" not in set(ny["code"])
        assert ny.loc[ny["class_year"] == 2024, "graduates"].sum() == 174434
        r = ny.dropna(subset=["enrolled"])
        parts = r[["enrolled_instate_public", "enrolled_instate_private", "enrolled_outstate"]].sum(axis=1)
        assert (parts == r["enrolled"]).all() and (r["enrolled_2yr"] + r["enrolled_4yr"] == r["enrolled"]).all()
        assert ny["school_id"].notna().all()

    @needs_outcomes
    def test_nebraska_outcomes(self):
        """Nebraska uses CCPE, classes 2008-2025 (class 2025 = first post class); every
        row from class 2015 links to CCD, no school twice in a class; rates are
        enrolled / on-time graduates; NDE's rate is kept for classes 2016-2023 only."""
        d = pd.read_parquet(state_outcomes.OUT)
        ne = d[d["state"] == "NE"]
        assert set(ne["window"]) == {"ne_year_after"}
        assert ne["class_year"].min() == 2008 and ne["class_year"].max() >= 2025
        assert ne.loc[ne["class_year"] >= 2015, "school_id"].notna().all()
        assert not ne.dropna(subset=["school_id"]).duplicated(["class_year", "school_id"]).any()
        r = ne.dropna(subset=["pct_enrolled"])
        assert ((100 * r["enrolled"] / r["graduates"] - r["pct_enrolled"]).abs() < 0.01).all()
        assert set(ne.dropna(subset=["pct_enrolled_nde_oct15"])["class_year"]) <= set(range(2016, 2024))

    @needs_outcomes
    def test_louisiana_outcomes(self):
        """One row per state x class x code; rates are percents; penroll is a share and
        exists from class 2014 (first graduation-rate year); Grambling Lab links 2013-2016."""
        d = pd.read_parquet(state_outcomes.OUT)
        la = d[d["state"] == "LA"]
        assert not d.duplicated(state_outcomes.KEY).any()
        assert la["class_year"].min() == 2012 and la["class_year"].max() >= 2024
        assert la["pct_enrolled"].dropna().between(0, 100).all()
        assert la["grad_rate"].dropna().between(0, 100).all()
        assert la["penroll"].dropna().between(0, 1).all()
        assert la.loc[la["class_year"] < 2014, "penroll"].isna().all()
        assert la.loc[la["class_year"] >= 2014, "penroll"].notna().mean() > 0.9
        il = d[d["state"] == "IL"]
        assert set(il["window"]) == {"il_12m_sep30"} and set(la["window"]) == {"la_fall_oct31"}
        assert il["class_year"].min() == 2013 and il["class_year"].max() >= 2024
        assert il["pct_enrolled"].dropna().between(0, 100).all()
        al = d[d["state"] == "AL"]
        assert set(al["window"]) == {"al_fall_public_instate"} and al["class_year"].min() == 2012
        assert (al["enrolled"] <= al["graduates"]).all() and al["school_id"].notna().mean() > 0.95
        md = d[d["state"] == "MD"]
        assert set(md["window"]) == {"md_within_1yr"} and md["class_year"].max() >= 2024
        assert md["pct_enrolled"].dropna().between(0, 100).all() and md["school_id"].notna().mean() > 0.95
        tx = d[d["state"] == "TX"]
        assert set(tx["window"]) == {"tx_fall_texas"} and tx["class_year"].min() == 2019
        assert "pct_enrolled_trackable" not in tx.columns and tx["school_id"].notna().all()   # dropped 2026-12-04
        ca = d[d["state"] == "CA"]
        assert set(ca["window"]) == {"ca_12m_any"} and ca["class_year"].min() == 2015
        assert not ca["code"].isin(["0000000", "0000001"]).any() and ca["school_id"].notna().mean() > 0.98
        ind = d[d["state"] == "IN"]
        assert set(ind["window"]) == {"in_year_after"} and ind["class_year"].min() == 2008
        assert not ind.loc[ind["school_id"].notna()].duplicated(["class_year", "school_id"]).any()
        nh = d[d["state"] == "NH"]
        assert set(nh["window"]) == {"nh_year_after"} and nh["class_year"].min() == 2016
        assert nh["school_id"].notna().mean() > 0.95 and nh["code"].str.fullmatch(r"\d{5}").all()
        ne = d[d["state"] == "NE"]
        assert set(ne["window"]) == {"ne_year_after"} and (ne["pct_enrolled"].dropna() >= 0).all()
        assert not ne.duplicated(["class_year", "code"]).any() and ne["school_id"].notna().mean() > 0.95
        gram = la[la["code"] == "031002"]
        assert gram["school_id"].notna().all() and set(gram["class_year"]) >= {2013, 2014, 2015, 2016}


# --- code/08_reduced_form.py: outcomes merged onto the panel, reduced form ----


class TestReducedForm:
    needs_rf = needs(reduced_form.OUT, "08_reduced_form.py")

    def test_outcome_sample_keeps_classes_with_data_and_balances(self):
        """Classes without any outcome are dropped; a school missing the outcome in a
        remaining class is dropped; no pre or no post class left -> None."""
        d = pd.DataFrame({"school_id": ["a"] * 3 + ["b"] * 3 + ["c"] * 3, "class_year": [2018, 2019, 2020] * 3,
                          "post": [False, False, True] * 3,
                          "enroll": [None, 0.5, 0.6, None, None, 0.7, None, 0.4, 0.5]})
        s = reduced_form.outcome_sample(d, "enroll")
        assert set(s["class_year"]) == {2019, 2020} and set(s["school_id"]) == {"a", "c"}
        assert reduced_form.outcome_sample(d[d["class_year"] < 2020], "enroll") is None

    @needs_rf
    def test_merge_is_one_to_one(self):
        """The merged panel has exactly the analysis panel's rows; enroll = pct / 100."""
        n = duckdb.sql(f"select count(*) from '{DERIVED / 'analysis_panel.parquet'}'").fetchone()[0]
        d = pd.read_parquet(reduced_form.PANEL_OUT, columns=["school_id", "class_year", "pct_enrolled", "enroll"])
        assert len(d) == n and not d.duplicated(["school_id", "class_year"]).any()
        r = d.dropna(subset=["enroll"])
        assert ((r["enroll"] - r["pct_enrolled"] / 100).abs() < 1e-12).all() and r["enroll"].between(0, 1).all()

    @staticmethod
    def covered_states(cols):
        """Rule for which states can be estimated, computed from the merged panel
        independently of step 8's sampling code: a state not excluded whose treated
        window rows have every column in `cols` in at least one pre-mandate and one
        post-mandate class. Grows by itself as new data arrive."""
        p = pd.read_parquet(reduced_form.PANEL_OUT, columns=["state", "treated", "in_window", "post", *cols])
        p = p[p["treated"] & p["in_window"] & p[cols].notna().all(axis=1)]
        both = p.groupby("state")["post"].agg(lambda x: x.any() and not x.all())
        return set(both[both].index) - set(first_stage.EXCLUDE_STATES)

    @needs_rf
    def test_graduate_ratio_test(self):
        """The graduate-ratio test runs main and trimmed versions in every state with a
        graduate-denominator first stage; trimming only drops schools."""
        t = pd.read_csv(reduced_form.OUT_GRAD_TEST)
        assert set(t["spec"]) == {"main", "main_trimmed"} and (t["se"] > 0).all()
        assert set(t["state"]) == set(pd.read_csv(reduced_form.OUT_FS_GRAD)["state"])
        w = t.pivot(index="state", columns="spec", values="n_schools")
        assert (w["main_trimmed"] <= w["main"]).all()

    @needs_rf
    def test_states_with_post_outcomes_only(self):
        """Exactly the states whose outcome covers a pre and a post window class are
        estimated (excluded states never are); LA has Deneault's spec."""
        out = pd.read_csv(reduced_form.OUT)
        assert set(out["state"]) == self.covered_states(["enroll"])
        assert not set(out["state"]) & set(first_stage.EXCLUDE_STATES)
        la = out[(out["state"] == "LA") & (out["spec"] == "deneault")]
        assert len(la) == 1 and la["outcome"].iloc[0] == "penroll"
        assert (out["n_schools"] <= out["schools_first_stage_sample"]).all() and (out["se"] > 0).all()

    def test_attrition_splits_no_outcome_and_partial(self):
        """Counted only over classes with outcome data: a school with none is
        `no_outcome`, one missing some is `partial`, complete schools are not counted."""
        d = pd.DataFrame({"school_id": list("aabbcc"), "class_year": [2019, 2020] * 3,
                          "enroll": [0.5, 0.6, None, None, 0.4, None]})
        assert reduced_form.attrition(d, "enroll") == {"dropped_no_outcome": 1, "dropped_partial_outcome": 1}

    @needs_rf
    def test_attrition_accounts_for_every_dropped_school(self):
        """First-stage schools = reduced-form schools + the two dropped counts."""
        out = pd.read_csv(reduced_form.OUT)
        dropped = out["dropped_no_outcome"] + out["dropped_partial_outcome"]
        assert (out["schools_first_stage_sample"] - out["n_schools"] == dropped).all()

    def test_graduate_denominator_rules(self):
        """fcr = completions / graduates, capped at 1; dose needs both dose classes;
        window classes without any graduate count in the state leave the window."""
        d = pd.DataFrame({"state": "LA", "school_id": ["a"] * 4 + ["b"] * 4, "class_year": [2015, 2016, 2017, 2018] * 2,
                          "dose_class_1": 2015, "dose_class_2": 2016, "in_window": True,
                          "completed_jun": [40, 60, 50, 10, 30, 30, 20, 10],
                          "outcome_graduates": [80, 50, 100, None, 60, None, 40, None]})
        g = reduced_form.with_graduate_denominator(d).set_index(["school_id", "class_year"])
        assert g.loc[("a", 2015), "fcr"] == 0.5 and g.loc[("a", 2016), "fcr"] == 1.0  # 60/50 capped
        assert g.loc[("a", 2015), "dose"] == 0.25 and pd.isna(g.loc[("b", 2015), "dose"])  # b lacks 2016
        assert not g.loc[("a", 2018), "in_window"] and g.loc[("a", 2017), "in_window"]

    @needs_rf
    def test_graduate_denominator_outputs(self):
        """The graduate first stage runs exactly where graduate counts cover a pre and a
        post window class; its reduced form where the outcome does too; on schools
        within the baseline main sample; the check table covers those states."""
        out = pd.read_csv(reduced_form.OUT).set_index(["state", "spec"])
        grad = out.xs("grad_denom", level="spec")
        fs_states = self.covered_states(["outcome_graduates"])
        fsg = pd.read_csv(reduced_form.OUT_FS_GRAD)
        assert set(fsg["state"]) == fs_states and (fsg["se"] > 0).all()
        assert set(grad.index) == fs_states & self.covered_states(["outcome_graduates", "enroll"])
        assert (grad["schools_first_stage_sample"] <= out.xs("main", level="spec").loc[grad.index, "schools_first_stage_sample"]).all()
        chk = pd.read_csv(reduced_form.OUT_GRAD_CHECK)
        assert set(grad.index) <= set(chk["state"]) and chk["ratio"].between(0.5, 1.5).all()


# --- code/09_summary_stats.py: summary statistics of the reduced-form sample --


summary_stats = load("summary_stats", "09_summary_stats.py")


class TestSummaryStats:
    needs_ss = needs(summary_stats.OUT_RF_STATE, "09_summary_stats.py")

    def test_school_means_use_pre_classes_and_locale_codes(self):
        """Post classes are ignored; locale 1x = city, 4x = rural; missing locale stays missing."""
        d = pd.DataFrame({"state": "LA", "school_id": ["a", "a", "a", "b"], "post": [False, False, True, False],
                          "locale": ["11", "11", "41", None], "charter": [True, True, True, None]})
        for c in set(summary_stats.VARS) - set(summary_stats.LOCALES) - {"charter"}:
            d[c] = [1.0, 3.0, 100.0, 5.0]
        m = summary_stats.school_means(d).set_index("school_id")
        assert m.loc["a", "enroll"] == 2.0 and m.loc["a", "city"] == 1.0 and m.loc["a", "rural"] == 0.0
        assert m.loc["a", "charter"] == 1.0 and pd.isna(m.loc["b", "city"]) and pd.isna(m.loc["b", "charter"])

    @needs_ss
    def test_counts_match_reduced_form_main(self):
        """School counts by state equal the reduced form's main-spec n_schools, and
        the dose quartiles split the same schools into four near-equal groups."""
        rf = pd.read_csv(reduced_form.OUT).query("spec == 'main'").set_index("state")["n_schools"]
        s = pd.read_csv(summary_stats.OUT_RF_STATE).query("variable == 'n_schools'").drop(columns=["variable", "stat"])
        assert s[rf.index].iloc[0].astype(int).to_dict() == rf.to_dict() and s["All"].iloc[0] == rf.sum()
        q = pd.read_csv(summary_stats.OUT_RF_DOSE).query("variable == 'n_schools'")
        assert q["All"].iloc[0] == rf.sum() and q[["Q1", "Q2", "Q3", "Q4"]].iloc[0].between(0.24 * rf.sum(), 0.26 * rf.sum()).all()

    @needs_ss
    def test_first_stage_counts_match_first_stage_main(self):
        """First-stage-sample school counts by state equal the first stage's main-spec n_schools."""
        fs = pd.read_csv(first_stage.OUT).query("spec == 'main'").set_index("state")["n_schools"]
        s = pd.read_csv(summary_stats.OUT_FS_STATE).query("variable == 'n_schools'")
        assert s[fs.index].iloc[0].astype(int).to_dict() == fs.to_dict() and s["All"].iloc[0] == fs.sum()



# --- code/10_export_tables.py: formatted results tables -----------------------


export_tables = load("export_tables", "10_export_tables.py")


class TestExportTables:
    def test_cell_formats(self):
        """Stars at the 10/5/1% cutoffs, SE on the next line, counts as whole numbers."""
        assert [export_tables.stars(p) for p in [0.2, 0.09, 0.04, 0.009]] == ["", "*", "**", "***"]
        assert export_tables.coef(0.1234, 0.0456, 0.03) == "0.123**<br>(0.046)"
        assert export_tables.count(77.0) == "77" and export_tables.num(1234.4) == "1,234" and export_tables.num(float("nan")) == ""

    @needs(export_tables.OUT, "10_export_tables.py")
    def test_every_estimated_state_appears(self):
        """Each state in the first-stage and reduced-form CSVs has a row in Tables 2 and 3,
        and a column in Table 1A (first-stage sample) and 1B (reduced-form sample)."""
        html = export_tables.OUT.read_text(encoding="utf-8")
        tables = {h.split(".")[0]: pd.read_html(StringIO(t))[0]
                  for h, t in re.findall(r"<h2>(.*?)</h2>(<table>.*?</table>)", html)}
        t1a, t1, t2, t3 = (tables[k] for k in ["Table 1A", "Table 1B", "Table 2", "Table 3"])
        fs, rf = (pd.read_csv(export_tables.TABLES / f) for f in ["first_stage_by_state.csv", "reduced_form_by_state.csv"])
        names = export_tables.STATE_NAMES
        assert {names[s] for s in fs["state"]} <= set(t2["State"]) and {names[s] for s in rf["state"]} <= set(t3["State"])
        assert set(rf["state"]) <= set(t1.columns) and set(fs["state"]) <= set(t1a.columns)

    @needs(export_tables.OUT, "10_export_tables.py")
    def test_graduation_and_heterogeneity_tables(self):
        """Table 6 has a row for every state in graduation_by_state.csv; Tables 7A/7B a column for
        every state and a row for every dimension in heterogeneity_by_state.csv (median version); 7C/7D
        the same with the pooled columns; 7E/7F the absolute version."""
        html = export_tables.OUT.read_text(encoding="utf-8")
        tables = {h.split(".")[0]: pd.read_html(StringIO(t))[0]
                  for h, t in re.findall(r"<h2>(.*?)</h2>(<table>.*?</table>)", html)}
        grad = pd.read_csv(export_tables.TABLES / "graduation_by_state.csv")
        assert {export_tables.STATE_NAMES[s] for s in grad["state"]} == set(tables["Table 6"]["State"])
        het = pd.read_csv(export_tables.TABLES / "heterogeneity_by_state.csv").query("version == 'median'")
        for key, o in [("Table 7A", "fcr"), ("Table 7B", "enroll")]:
            h = het[het["outcome"] == o]
            assert set(h["state"]) == set(tables[key].columns[1:])
            assert len(tables[key]) == h["dimension"].nunique()
        # 7C/7D: the pooled (shrunk) theta for the same cells, plus the pooled average and a new state
        for key, o in [("Table 7C", "fcr"), ("Table 7D", "enroll")]:
            h = het[het["outcome"] == o]
            assert list(tables[key].columns[-2:]) == ["Pooled average", "New state"]
            assert set(h["state"]) == set(tables[key].columns[1:-2]) and len(tables[key]) == h["dimension"].nunique()
        # 7E/7F: the absolute version, one row per absolute trait, units as in step 15
        assert set(export_tables.ABSOLUTE_UNIT_LABELS) == set(heterogeneity.ABSOLUTE_UNITS)
        absol = pd.read_csv(export_tables.TABLES / "heterogeneity_by_state.csv").query("version == 'absolute'")
        for key, o in [("Table 7E", "fcr"), ("Table 7F", "enroll")]:
            a = absol[absol["outcome"] == o]
            assert set(a["state"]) == set(tables[key].columns[2:]) and len(tables[key]) == a["dimension"].nunique()

    def test_waiver_tier(self):
        """Staff beats superintendent; a good-faith attestation is not a waiver; no-diploma states, family-only,
        district-set and no-requirement texts map to their tiers."""
        t = export_tables.waiver_tier
        assert t("parent; student 18+; school counselor for good cause") == "School or district staff"
        assert t("parent or guardian; principal or designee; student 19+") == "School or district staff"
        assert t("parent; student; principal may attest the district made a good-faith effort to assist") \
            == "Family or adult student only"
        assert t("parent or guardian; LEA must exempt a pupil unable to complete", "none") == "School or district staff"
        assert t("parent or guardian; student 18+", "none") == "No diploma consequence"
        assert t("parent; emancipated or adult student; superintendent may waive") == "Superintendent (district or state)"
        assert t("parent or guardian; student 18+") == "Family or adult student only"
        assert t("conditions set by the local education provider") == "Set by the district"
        assert t("n/a") == t(float("nan")) == "No student requirement"

    @needs(export_tables.OUT, "10_export_tables.py")
    def test_first_class_and_waiver_tables(self):
        """Table 8 has a row for every state with a main FAFSA e = 0 coefficient, whose e = 0 cell matches
        the event-study CSV; Table 9 has a row for every state in state_mandates.csv."""
        html = export_tables.OUT.read_text(encoding="utf-8")
        tables = {h.split(".")[0]: pd.read_html(StringIO(t))[0]
                  for h, t in re.findall(r"<h2>(.*?)</h2>(<table>.*?</table>)", html)}
        es = export_tables.event_coefs().xs(0, level="e")
        t8 = tables["Table 8"].set_index("State")
        assert set(t8.index) == {export_tables.STATE_NAMES[s] for s in es.index}
        for st, r in es.iterrows():
            assert t8.loc[export_tables.STATE_NAMES[st], "e = 0"].startswith(f"{r.beta:.3f}")
        pol = pd.read_csv(export_tables.POLICY)
        assert set(tables["Table 9"]["State"]) == {export_tables.STATE_NAMES[s] for s in pol["state"]}
        assert set(pol["lea_support"]) <= set(export_tables.LEA_SUPPORT)   # every support category has a label
        assert pol["law_url"].str.match(r"https?://\S+$").all()   # one link per state, to the law's text
        laws = (export_tables.TEX / "appendix-state-laws.tex").read_text()
        assert laws.count(r"\href{") == len(pol)

    @needs(export_tables.OUT, "10_export_tables.py")
    def test_appendix_tables(self):
        """Table A1 has a row per state in event_study_pretrends.csv; A3 a row per pooling fit with the headline
        cell matching pooling_hyper.csv; A4 a row per joint-model parameter; A5 a row per left-out state with
        a † exactly where the estimate is outside its leave-one-out interval."""
        html = export_tables.OUT.read_text(encoding="utf-8")
        tables = {h.split(".")[0]: pd.read_html(StringIO(t))[0]
                  for h, t in re.findall(r"<h2>(.*?)</h2>(<table>.*?</table>)", html)}
        names = export_tables.STATE_NAMES
        pt = pd.read_csv(export_tables.TABLES / "event_study_pretrends.csv")
        assert set(tables["Table A1"]["State"]) == {names[s] for s in pt["state"]}
        a3 = tables["Table A3"]
        assert len(a3) == len(export_tables.POOL_FITS)
        mu = pd.read_csv(export_tables.TABLES / "pooling_hyper.csv").query(
            "input_spec == 'common_window' and model == 'no_covariate' and prior == 'main' "
            "and outcome == 'fafsa_completion' and parameter == 'mu'")["mean"].iloc[0]
        assert a3.iloc[0]["FAFSA completion: μ"].startswith(f"{mu:.3f}")
        assert len(tables["Table A4"]) == len(export_tables.JOINT_PARAMS)
        loo = pd.read_csv(export_tables.TABLES / "pooling_loo.csv").query(
            "input_spec == 'common_window' and outcome == 'fafsa_completion'").set_index("dropped")
        a5 = tables["Table A5"].set_index("State")
        for st, r in loo.iterrows():
            assert ("†" in a5.loc[names[st], "FAFSA completion: predicted"]) == (not r.inside_95)

    def test_tex_text(self):
        """Plain text -> LaTeX: stars as superscripts, minus signs and ranges, special characters escaped,
        symbols in math mode, no '-0.000'; an unknown non-ASCII character raises instead of breaking the build."""
        tex = export_tables.tex_text
        assert tex("0.377***") == "0.377$^{***}$" and tex("-0.010") == "$-$0.010"
        assert tex("2015-2019") == "2015--2019" and tex("2-year college") == "2-year college"
        assert tex("Md. Code Educ. § 7-212") == r"Md. Code Educ. \S{} 7-212"   # statute numbers keep the hyphen
        assert tex("e = -1") == "e = $-$1" and tex("[-0.034, 0.157]") == "[$-$0.034, 0.157]"
        assert tex("σ_β (SD) & 50% of share_frl") == r"$\sigma_\beta$ (SD) \& 50\% of share\_frl"
        assert tex("Louisiana*^{1}") == "Louisiana$^{*}$$^{1}$" and tex("✓") == r"$\checkmark$"
        assert export_tables.fmt(-0.0004) == "0.000" and export_tables.fmt(-0.0006) == "-0.001"
        with pytest.raises(ValueError):
            tex("é")
        # a link becomes \href with its label escaped and the URL's % and # escaped
        assert export_tables.tex_lines('<a href="https://a.gov/x_1?y=2&amp;z=3%20#s">§ 7-212</a>', 40) == [
            r"\href{https://a.gov/x_1?y=2&z=3\%20\#s}{\S{} 7-212}"]
        # a coefficient cell becomes two stacked rows; header newlines break lines
        t = export_tables.Table(["State", "Main\nestimate"], [["Texas", export_tables.coef(0.1, 0.02, 0.001)]])
        assert export_tables.tex_table(t).splitlines()[2:7] == [
            r"State & Main \\", r" & estimate \\", r"\midrule", r"Texas & 0.100$^{***}$ \\", r" & (0.020) \\"]

    @needs(export_tables.OUT, "10_export_tables.py")
    def test_tex_tables_are_well_formed(self):
        """Every LaTeX table is one ASCII-only booktabs tabular whose rows each have as many cells as the
        column spec has columns (a stray & or a lost cell would break the paper build)."""
        files = sorted(export_tables.TEX.glob("*.tex"))
        assert len(files) >= 27
        for f in files:
            text = f.read_text(encoding="utf-8")
            assert text.isascii(), f.name
            lines = text.splitlines()
            spec = re.fullmatch(r"\\begin\{tabular\}\{(.*)\}", lines[0])[1]
            ncol = len(re.findall(r"[lcr]|p\{[^}]*\}", spec))
            assert lines[1] == r"\toprule" and lines[-2:] == [r"\bottomrule", r"\end{tabular}"], f.name
            for row in (x for x in lines if x.endswith(r"\\")):
                cells = re.sub(r"\\href\{[^}]*\}", "", row)   # a URL's & is not a column break
                assert len(re.findall(r"(?<!\\)&", cells)) == ncol - 1, (f.name, row)

    @needs(export_tables.OUT, "10_export_tables.py")
    def test_paper_tables_match_results(self):
        """The paper's tables carry the numbers of the result CSVs: Table 3 (Table 4) a row per state with the
        main FAFSA completion (college-going) coefficient; Table 2 a check exactly where a state has each
        estimate; Table 5's μ and Table 6's Pennsylvania prediction as in pooling_hyper.csv (joint model)."""
        html = export_tables.OUT.read_text(encoding="utf-8")
        tables = {h.split(".")[0]: pd.read_html(StringIO(t))[0]
                  for h, t in re.findall(r"<h2>(.*?)</h2>(<table>.*?</table>)", html)}
        names = export_tables.STATE_NAMES
        for key, file in [("Paper Table 3", "first_stage_by_state.csv"), ("Paper Table 4", "reduced_form_by_state.csv")]:
            est = pd.read_csv(export_tables.TABLES / file).query("spec == 'main'")
            t = tables[key].set_index("State")
            assert list(t.index) == [names[s] for s in STUDY_STATES if s in set(est["state"])]
            for r in est.itertuples():
                assert t.loc[names[r.state], "Main"].startswith(export_tables.fmt(r.beta))
        fs = set(pd.read_csv(export_tables.TABLES / "first_stage_by_state.csv").query("spec == 'main'")["state"])
        t2 = tables["Paper Table 2"].set_index("State")
        assert set(t2.index[t2["FAFSA completion?"] == "✓"]) == {names[s] for s in fs} and len(t2) == len(STUDY_STATES)
        h = export_tables.paper_hyper()
        t5 = tables["Paper Table 5"]
        mu = h.loc[("fafsa_completion", "covariate", "mu"), "mean"]
        row = t5[(t5["Outcome"] == "FAFSA completion") & (t5["Model"] == "covariates")].iloc[0]
        assert row["μ (average effect)"].startswith(export_tables.fmt(mu))
        pa = h.loc[("college_enrollment", "covariate", "predict_PA"), "mean"]
        assert tables["Paper Table 7"].set_index("Outcome").loc["College-going", "Pennsylvania"].startswith(export_tables.fmt(pa))


# --- code/11_event_study.py: event study and pre-trend tests -------------------


event_study = load("event_study", "11_event_study.py")


class TestEventStudy:
    def test_regressor_names(self):
        """Event-time regressors are named by sign and distance: e = -3 -> es_m3, e = 0 -> es_p0."""
        assert [event_study.es_name(k) for k in [-3, 0, 2]] == ["es_m3", "es_p0", "es_p2"]

    def test_recovers_known_dynamics(self):
        """On simulated data with y = 0.2 * dose * post + noise-free FE, beta_k = 0 before e = 0 and 0.2 after."""
        rows = [{"school_id": f"s{i}", "class_year": 2018 + t, "e": t - 3, "dose": i / 10, "weight": 1.0, "x": (i * t) % 3,
                 "y": 0.1 * i + 0.01 * t + 0.2 * (i / 10) * (t >= 3)} for i in range(10) for t in range(6)]
        coefs, tests = event_study.event_study(pd.DataFrame(rows), ["x"], "y")
        b = coefs.set_index("e")["beta"]
        assert b[[-3, -2, -1]].abs().max() < 1e-8 and (b[[0, 1, 2]] - 0.2).abs().max() < 1e-8
        assert set(tests["test"]) == {"pre_all", "pre_no_dose"}

    @needs(event_study.OUT_COEF, "11_event_study.py")
    def test_clean_dose_outputs(self):
        """clean_dose runs exactly in the states whose dose it moves, in the first stage
        and the event study; its pre_no_dose test leaves out its own dose classes."""
        timing = pd.read_parquet(DERIVED / "policy_timing.parquet").query("school_id.isna()").set_index("state")
        fs = pd.read_csv(first_stage.OUT)
        main = set(fs.query("spec == 'main'")["state"])
        shifted = {s for s in main if timing.loc[s, "dose_shifted"]}
        assert set(fs.query("spec == 'clean_dose'")["state"]) == shifted
        t = pd.read_csv(event_study.OUT_TEST).query("spec == 'clean_dose' and test == 'pre_no_dose'")
        assert set(t["state"]) == shifted
        for r in t.dropna(subset=["classes"]).itertuples():
            dose_e = {int(timing.loc[r.state, c] - timing.loc[r.state, "first_covered_class"])
                      for c in ["dose_clean_class_1", "dose_clean_class_2"]}
            assert not {int(k) for k in r.classes.split(",")} & (dose_e | {-1})

    @needs(event_study.OUT_COEF, "11_event_study.py")
    def test_outputs(self):
        """Every main (and graduate-denominator) first-stage state has a FAFSA event study; the reference class is 0 with
        no SE; for main and grad_denom (dose classes e = -3, -2), pre_no_dose tests only
        classes at or before e = -4 (clean_dose: see test_clean_dose_outputs)."""
        c, t = pd.read_csv(event_study.OUT_COEF), pd.read_csv(event_study.OUT_TEST)
        fs = set(pd.read_csv(first_stage.OUT).query("spec == 'main'")["state"])
        assert fs == set(c.query("spec == 'main' and outcome == 'fcr'")["state"])
        grad = set(pd.read_csv(reduced_form.OUT_FS_GRAD)["state"])
        assert grad == set(c.query("spec == 'grad_denom' and outcome == 'fcr'")["state"])
        ref = c[c["e"] == event_study.REF]
        assert (ref["beta"] == 0).all() and (ref["se"] == 0).all()
        assert len(ref) == c.groupby(["state", "spec", "outcome"]).ngroups
        e = t.query("test == 'pre_no_dose' and spec in ['main', 'grad_denom']")["classes"] \
            .dropna().str.split(",").explode().astype(int)
        assert (e <= -4).all()


    @needs(event_study.OUT_DENEAULT, "11_event_study.py")
    def test_deneault_replication(self):
        """Louisiana replication: each step's pooled beta and sample equal steps 6/8's estimate for that spec
        (Deneault's outcome: the deneault reduced form, which uses penroll in Louisiana); 2018 and 2019 effects
        are present except 2019 in the common window, which ends in 2018."""
        r = pd.read_csv(event_study.OUT_DENEAULT)
        assert len(r) == 2 * len(event_study.DENEAULT_STEPS)
        src = {"fafsa_completion": pd.read_csv(first_stage.OUT), "college_enrollment": pd.read_csv(reduced_form.OUT)}
        for x in r.itertuples():
            if x.outcome == "college_enrollment" and x.spec == "deneault" and x.y == "enroll":
                continue   # screens without her outcome: no steps 6/8 counterpart
            s = src[x.outcome].query("state == 'LA' and spec == @x.spec").iloc[0]
            assert abs(x.beta_post - s.beta) < 1e-9 and x.n_schools == s.n_schools, (x.step, x.outcome)
        assert r["beta_2018"].notna().all()
        assert set(r.loc[r["beta_2019"].isna(), "spec"]) == {"common_window"}


# ---- 12_aggregation.R ------------------------------------------------------------------------

POOL_STATES = OUTPUT / "tables" / "pooling_states.csv"


@needs(POOL_STATES, "12_aggregation.R")
class TestAggregation:
    def test_pooled_states_match_main_estimates(self):
        """Both pooling models use exactly the common-window states and estimates of steps 06 and 08."""
        p = pd.read_csv(POOL_STATES)
        src = {"fafsa_completion": pd.read_csv(OUTPUT / "tables" / "first_stage_by_state.csv"),
               "college_enrollment": pd.read_csv(OUTPUT / "tables" / "reduced_form_by_state.csv")}
        for outcome, df in src.items():
            main = df.query("spec == 'common_window'").set_index("state")["beta"].sort_index()
            for model in ["no_covariate", "covariate"]:
                got = p.query("outcome == @outcome and model == @model").set_index("state")["beta"].sort_index()
                pd.testing.assert_series_equal(got, main, check_names=False)

    def test_shrinkage_toward_pooled_mean(self):
        """Pooled mu lies within the range of state estimates (no covariate; there center_mean = mu),
        sigma_beta >= 0, and in both models each state's pooled effect lies between its own
        estimate and its center mu + (Z_k - Zbar)'delta (up to simulation noise)."""
        h = pd.read_csv(OUTPUT / "tables" / "pooling_hyper.csv").query(
            "input_spec == 'common_window' and model == 'no_covariate' and prior == 'main'")
        p = pd.read_csv(POOL_STATES)
        assert (h.query("parameter == 'sigma_beta'")["q025"] >= 0).all()
        for outcome, d in p.query("model == 'no_covariate'").groupby("outcome"):
            mu = h.query("outcome == @outcome and parameter == 'mu'")["mean"].item()
            assert d["beta"].min() <= mu <= d["beta"].max()
            # separate fits with separate draws, so center_mean equals mu up to simulation noise
            assert d["center_mean"].nunique() == 1 and abs(d["center_mean"].iloc[0] - mu) < 0.005
        lo, hi = p[["beta", "center_mean"]].min(axis=1), p[["beta", "center_mean"]].max(axis=1)
        assert ((p["beta_k_mean"] >= lo - 0.005) & (p["beta_k_mean"] <= hi + 0.005)).all()
        # each center's 95% interval contains its mean and is shared by states with identical traits
        assert ((p["center_q025"] <= p["center_mean"]) & (p["center_mean"] <= p["center_q975"])).all()
        traits = ["completion_only", "alt_app", "lea_assist", "staff_waiver"]
        assert (p.groupby(["outcome", "model"] + traits)["center_q025"].nunique() == 1).all()

    def test_pooling_metrics(self):
        """omega_k = se_k^2 / (sigma_beta^2 + se_k^2) lies in (0, 1) and rises with se_k; omega_bar is
        its average, in each outcome and model."""
        p = pd.read_csv(POOL_STATES)
        assert p["omega_k"].between(0, 1).all() and p["lambda_gp"].between(0, 1).all()
        for _, d in p.groupby(["outcome", "model"]):
            assert d["omega_bar"].nunique() == 1 and abs(d["omega_bar"].iloc[0] - d["omega_k"].mean()) < 1e-12
            assert (d.sort_values("se")["omega_k"].diff().dropna() >= 0).all()

    def test_holdout_predictions_and_loo(self):
        """CT and PA have predictions in every model; leave-one-out drops each pooled state once."""
        h = pd.read_csv(OUTPUT / "tables" / "pooling_hyper.csv")
        n_models = h.groupby(["input_spec", "outcome", "model", "prior"]).ngroups
        assert set(h["input_spec"]) == {"common_window", "main"}
        assert set(h.query("input_spec == 'main'")["prior"]) == {"main"}   # window sensitivity: main prior only
        assert (h["parameter"].isin(["predict_CT", "predict_PA"])).sum() == 2 * n_models
        loo, p = pd.read_csv(OUTPUT / "tables" / "pooling_loo.csv"), pd.read_csv(POOL_STATES).query("model == 'no_covariate'")
        assert sorted(zip(loo["outcome"], loo["dropped"])) == sorted(zip(p["outcome"], p["state"]))

    def test_joint_covariates(self):
        """pooling_covariates_joint.csv: every policy slope at each slope SD, z = 1 states that follow state_mandates.csv (staff_waiver = Table 9's staff tier) among the
        pooled states, slope SDs halved for enrollment like the other priors, and slope intervals that widen as the
        ridge prior loosens."""
        j = pd.read_csv(OUTPUT / "tables" / "pooling_covariates_joint.csv")
        pol = pd.read_csv(export_tables.POLICY).set_index("state")
        tier = pd.Series([export_tables.waiver_tier(w, g) for w, g in zip(pol["waiver_by"], pol["graduation_consequence"])],
                         index=pol.index)
        alt = pol["alternative_application"]
        rule = {"completion_only": pol["graduation_consequence"] == "none",
                "alt_app": ~alt.str.startswith("none"),   # any application other than the FAFSA (DECISIONS 2026-12-05)
                "lea_assist": pol["lea_support"] == "assist", "staff_waiver": tier == "School or district staff"}
        pooled = pd.read_csv(POOL_STATES).query("model == 'no_covariate'").groupby("outcome")["state"].apply(set)
        base, scale = {"tight": 0.025, "main": 0.05, "loose": 0.1}, {"fafsa_completion": 1, "college_enrollment": 0.5}
        assert set(j["slope_prior"]) == set(base)
        assert np.allclose(j["slope_sd"], j["slope_prior"].map(base) * j["outcome"].map(scale))
        assert "nuisance" not in j and "instate_only" not in set(j["parameter"])   # removed (DECISIONS 2026-12-04)
        for (o, sd), d in j.groupby(["outcome", "slope_sd"]):
            assert d["n_states"].iloc[0] == len(pooled[o])
            assert set(d["parameter"]) == {"mu", "sigma_beta"} | set(rule)
            assert ((d["q025"] <= d["mean"]) & (d["mean"] <= d["q975"])).all()
        for _, r in j.query("parameter in @rule").iterrows():
            x = rule[r["parameter"]]
            assert set(r["states_x1"].split()) == set(x[x].index) & pooled[r["outcome"]]
        width = j.query("parameter in @rule").assign(w=lambda d: d["q975"] - d["q025"])
        assert width.groupby(["outcome", "parameter"]).apply(
            lambda d: d.sort_values("slope_sd")["w"].is_monotonic_increasing).all()

    @pytest.mark.skipif(not (OUTPUT / "tables" / "pooling_baggr_check.csv").exists(),
                        reason="run code/13_baggr_check.R first (needs baggr)")
    def test_baggr_check(self):
        """baggr (MCMC) reproduces every exact main-prior parameter, and its chains converged."""
        c = pd.read_csv(OUTPUT / "tables" / "pooling_baggr_check.csv")
        h = pd.read_csv(OUTPUT / "tables" / "pooling_hyper.csv").query("input_spec == 'common_window' and prior == 'main'")
        assert len(c) == len(h)
        assert c["match"].all() and (c["max_rhat"] < 1.01).all()


# ---- 15_heterogeneity.py, 16_pool_heterogeneity.R -------------------------------------------

heterogeneity = load("heterogeneity", "15_heterogeneity.py")
HET = OUTPUT / "tables" / "heterogeneity_by_state.csv"


class TestHeterogeneity:
    def test_group_var(self):
        """Median split is 0/1 above the median (binary traits pass through); z-score has mean 0, SD 1."""
        z = pd.Series([0.1, 0.2, 0.3, 0.4])
        assert heterogeneity.group_var(z, "poverty", "median").tolist() == [0, 0, 1, 1]
        assert heterogeneity.group_var(pd.Series([0.0, 1.0, 1.0]), "rural", "median").tolist() == [0, 1, 1]
        zs = heterogeneity.group_var(z, "poverty", "zscore")
        assert abs(zs.mean()) < 1e-12 and abs(zs.std() - 1) < 1e-12

    def test_absolute_version(self):
        """Absolute Z is (Z - common center) / unit in every state; FRL poverty and binary traits get no
        absolute version."""
        z = pd.Series([0.1, 0.2, 0.3, 0.4])
        za = heterogeneity.group_var(z, "hispanic", "absolute", center=0.2)
        assert np.allclose(za, (z.clip(z.quantile(0.01), z.quantile(0.99)) - 0.2) / 0.10)
        assert heterogeneity.versions("poverty") == ["median", "zscore"]
        assert heterogeneity.versions("rural") == ["median"]
        assert heterogeneity.versions("dist_2yr") == ["median", "zscore", "absolute"]

    def test_trait_helpers(self):
        """Nearest-college distance is great-circle km; the trait year is the newest one ending by the
        reference class (else the oldest); NYC schools match CRDC's NYC DOE rows on the school part."""
        km = heterogeneity.nearest_km(pd.DataFrame({"lat": [0.0], "lon": [0.0]}),
                                      pd.DataFrame({"lat": [0.0, 10.0], "lon": [1.0, 0.0]}))
        assert abs(km[0] - 111.19) < 0.1                  # 1 degree of longitude at the equator
        assert heterogeneity.pick_year([2016, 2018, 2021], 2020) == 2018
        assert heterogeneity.pick_year([2016, 2018], 2015) == 2016
        crdc = pd.DataFrame({"nces_id": ["362058001234", "010000100001"], "el_share": [0.2, 0.0]})
        ids = pd.DataFrame({"school_id": [1, 2], "nces_id": ["360007601234", "010000100001"]})
        got = ids.merge(heterogeneity.crdc_for(crdc, ids), on="nces_id", how="left")
        assert got["el_share"].tolist() == [0.2, 0.0]

    def test_triple_diff_recovers_theta(self):
        """On simulated data with a known effect of 0.1 in low-Z and 0.3 in high-Z schools, plus a
        separate high-Z trend, the triple difference recovers b = 0.1 and theta = 0.2."""
        rng = np.random.default_rng(0)
        n, classes = 200, [2019, 2020, 2021, 2022]
        d = pd.DataFrame([(i, c) for i in range(n) for c in classes], columns=["school_id", "class_year"])
        d["dose"] = d["school_id"].map(dict(enumerate(rng.uniform(0, 0.6, n))))
        d["z"] = (d["school_id"] % 2).astype(float)
        d["post"] = d["class_year"] == 2022
        d["x"] = rng.normal(size=len(d))
        d["weight"] = 1.0
        d["y"] = (0.5 + 0.01 * d["school_id"] % 7 + 0.03 * d["z"] * (d["class_year"] - 2019)
                  + d["dose"] * d["post"] * (0.1 + 0.2 * d["z"]) + rng.normal(0, 0.01, len(d)))
        r = heterogeneity.triple_diff(d, ["x"], "y", "z")
        assert abs(r["beta"] - 0.1) < 0.02 and abs(r["theta"] - 0.2) < 0.02

    @needs(HET, "15_heterogeneity.py")
    def test_outputs(self):
        """Common-window samples: each state x outcome x dimension x version once; median groups are
        roughly halves (binary traits excepted); beta_high = beta + theta; pooled cells cover every input cell."""
        h = pd.read_csv(HET)
        assert not h.duplicated(["state", "outcome", "dimension", "version"]).any()
        m = h.query("version == 'median'")
        assert np.allclose(m["beta_high"], m["beta"] + m["theta"])
        cont = m[~m["dimension"].isin(heterogeneity.BINARY)]   # binary traits (rural) are not split at the median
        share = cont["n_high"] / cont["n_schools"]
        assert share.between(0.4, 0.6).all()
        assert (h["theta_se"] > 0).all() and set(h["outcome"]) <= {"fcr", "enroll"}
        fs_main = pd.read_csv(OUTPUT / "tables" / "first_stage_by_state.csv").query("spec == 'common_window'")
        n = h.query("outcome == 'fcr' and dimension == 'poverty' and version == 'median'").set_index("state")["n_schools"]
        assert (n <= fs_main.set_index("state")["n_schools"].reindex(n.index)).all()
        pooled = OUTPUT / "tables" / "pooling_heterogeneity.csv"
        if pooled.exists():
            p = pd.read_csv(pooled)
            assert set(zip(p["outcome"], p["dimension"], p["version"])) == set(zip(h["outcome"], h["dimension"], h["version"]))
            assert (p.query("parameter == 'sigma_beta'")["q025"] >= 0).all()
            # Meager Sec. V.A (DECISIONS 2026-12-04): b and theta pooled separately, no state covariates
            assert set(p["term"]) == {"b", "theta"} and set(p["parameter"]) == {"mu", "sigma_beta", "new_state"}
            hyp = p.pivot_table(index=["outcome", "dimension", "version", "term"], columns="parameter", values="q975") \
                - p.pivot_table(index=["outcome", "dimension", "version", "term"], columns="parameter", values="q025")
            assert (hyp["new_state"] > hyp["mu"]).all()          # a new state is less certain than the average
        states = OUTPUT / "tables" / "pooling_heterogeneity_states.csv"
        if states.exists() and pooled.exists():
            s = pd.read_csv(states).query("term == 'theta'")
            k = ["outcome", "dimension", "version", "state"]
            got = s.merge(h, on=k)
            assert len(s) == len(h) == len(got) and np.allclose(got["estimate"], got["theta"])
            mu = p.query("term == 'theta' and parameter == 'mu'").set_index(k[:3])["mean"]
            c = got.join(mu.rename("mu"), on=k[:3])
            lo, hi = np.minimum(c["estimate"], c["mu"]), np.maximum(c["estimate"], c["mu"])
            assert c["shrunk_mean"].between(lo - 0.01, hi + 0.01).all()   # shrunk toward mu (draw noise 0.01)
        if "absolute" in set(h["version"]):
            a = h.query("version == 'absolute'")
            assert set(a["dimension"]) <= set(heterogeneity.ABSOLUTE_UNITS) and a["z_center"].notna().all()
            assert (a.groupby(["outcome", "dimension"])["z_center"].nunique() == 1).all()   # one center for all states
        traits = pd.read_parquet(heterogeneity.TRAITS_OUT)
        assert not traits.duplicated(["state", "school_id"]).any()
        assert (traits["crdc_year"] <= traits.groupby("state")["crdc_year"].transform("max")).all()


# ---- 18_pool_graduation.R ------------------------------------------------------------------


@needs(OUTPUT / "tables" / "pooling_graduation_hyper.csv", "18_pool_graduation.R")
def test_pool_graduation_matches_inputs():
    """The graduation pooling uses every state in graduation_by_state.csv once, with its estimate and
    SE unchanged; every pooled effect lies between the state's own estimate and the center."""
    g = pd.read_csv(OUTPUT / "tables" / "graduation_by_state.csv").query("spec == 'common_window'").set_index("state")
    st = pd.read_csv(OUTPUT / "tables" / "pooling_graduation_states.csv").query("model == 'no_covariate'").set_index("state")
    assert set(st.index) == set(g.index)
    assert np.allclose(st["beta"], g.loc[st.index, "beta"]) and np.allclose(st["se"], g.loc[st.index, "se"])
    lo, hi = np.minimum(st["beta"], st["center_mean"]), np.maximum(st["beta"], st["center_mean"])
    assert st["beta_k_mean"].between(lo - 0.005, hi + 0.005).all()
    h = pd.read_csv(OUTPUT / "tables" / "pooling_graduation_hyper.csv")
    assert (h["n_states"] == len(g)).all() and set(h["input_spec"]) == {"common_window", "main"}


# ---- 17_graduation.py -----------------------------------------------------------------------

GRAD_RATES = DERIVED / "graduation_rates.parquet"


@needs(GRAD_RATES, "17_graduation.py")
class TestGraduation:
    def test_rates(self):
        """One row per state x class x code, rates in [0, 100], almost all linked to CCD, and
        every state with a reader present (Oklahoma has no school ACGR)."""
        r = pd.read_parquet(GRAD_RATES)
        assert not r.duplicated(["state", "class_year", "code"]).any()
        assert r["grad_rate"].dropna().between(0, 100).all()
        assert set(r["state"]) == set(state_files.GRAD_READERS) and "OK" not in set(r["state"])
        assert r["school_id"].notna().mean() > 0.99

    def test_federal_definition(self):
        """Each state's rate agrees with EDFacts (federal ACGR) for the same school and class:
        at least 75% of exact rates inside the EDFacts range, correlation above 0.6."""
        c = pd.read_csv(OUTPUT / "tables" / "graduation_edfacts_check.csv")
        assert set(c["state"]) == set(state_files.GRAD_READERS)
        assert (c["share_inside_range"] >= 0.75).all() and (c["corr_with_midpoint"] > 0.6).all()

    def test_estimates_leave_denominator_alone(self):
        """Both specs per state; the graduate counts used for the FAFSA denominator are not
        read from the graduation files (step 7's state_outcomes has no gradrate column)."""
        e = pd.read_csv(OUTPUT / "tables" / "graduation_by_state.csv")
        assert set(e["spec"]) == {"common_window", "main"} and (e["se"] > 0).all()
        assert "gradrate" not in pd.read_parquet(DERIVED / "state_outcomes.parquet").columns



# ---- Paper (paper/paper.qmd, step 19) ------------------------------------------------------
PAPER_SRC = ROOT / "paper" / "paper.qmd"


def test_paper_inputs_exist():
    """Every \\stat, \\tbl and \\fig in the paper source names a file the analysis writes."""
    needs(OUTPUT / "paper" / "stats" / "n-states-fafsa.txt", "19_paper_stats.py")
    src = PAPER_SRC.read_text()
    wanted = [OUTPUT / "paper" / "stats" / f"{n}.txt" for n in re.findall(r"\\stat\{([^}]+)\}", src)]
    wanted += [OUTPUT / "paper" / "tables" / f"{n}.tex"
               for n in re.findall(r"\\(?:wide)?tbl(?:\[[^\]]*\])?\{([^}]+)\}", src) if n != "#2"]
    wanted += [OUTPUT / "paper" / "figures" / f"{n}.pdf" for n in re.findall(r"\\fig(?:\[[^\]]*\])?\{([^}]+)\}", src)
               if n != "#2"]
    missing = [str(p.relative_to(ROOT)) for p in wanted if not p.exists()]
    assert len(wanted) > 50 and not missing, missing


def test_paper_stats_match_tables():
    """The quoted numbers agree with the result CSVs they come from."""
    needs(OUTPUT / "paper" / "stats" / "n-states-fafsa.txt", "19_paper_stats.py")
    stat = lambda n: (OUTPUT / "paper" / "stats" / f"{n}.txt").read_text()
    fs = pd.read_csv(OUTPUT / "tables" / "first_stage_by_state.csv").query("spec == 'main'").set_index("state")
    rf = pd.read_csv(OUTPUT / "tables" / "reduced_form_by_state.csv").query("spec == 'main'")
    assert stat("n-states-fafsa-num") == str(len(fs)) and stat("n-states-college-num") == str(len(rf))
    assert stat("la-fafsa-beta") == f"{fs.loc['LA', 'beta']:.3f}"
    assert float(stat("la-fafsa-beta-pp")) == pytest.approx(100 * float(stat("la-fafsa-beta")))
    h = pd.read_csv(OUTPUT / "tables" / "pooling_hyper.csv").query(
        "input_spec == 'common_window' and prior == 'main' and model == 'covariate'").set_index(["outcome", "parameter"])
    assert float(stat("mu-fafsa-cov-pp")) == pytest.approx(100 * round(h.loc[("fafsa_completion", "mu"), "mean"], 3))
    assert stat("sigma-college-cov") == f"{h.loc[('college_enrollment', 'sigma_beta'), 'mean']:.3f}"
    traits = pd.read_csv(OUTPUT / "tables" / "policy_traits.csv")
    assert stat("n-staff-waive-num") == str(int(traits["staff_waiver"].eq(1).sum()))


def test_reference_class_is_e_minus_1():
    """In every estimated state the reference class is the class before the first covered class, the e = -1
    that the event study (step 11) omits."""
    from config import EXCLUDE_STATES
    needs(DERIVED / "analysis_panel.parquet", "05_build_analysis_panel.py")
    n_bad = query(f"SELECT count(*) FROM p WHERE state NOT IN ({sql_list(EXCLUDE_STATES)}) "
                  "AND reference_class - first_covered_class != -1", p=DERIVED / "analysis_panel.parquet")
    assert n_bad == 0
