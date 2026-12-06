# Code

Run every script from the repository root with `uv run --locked python code/<script>.py`, or rebuild everything with `bash run.sh`. Paths and the list of study states (`STUDY_STATES`) come from `config.py`. Each script's docstring has the full details.

## Pipeline (first stage)

| Step | Script | Reads | Writes | What it does |
|---|---|---|---|---|
| 0 | `00_download_raw_data.py [GROUPS]` | `sources.py` | `data/raw/`, `data/raw/download_manifest.csv`, `output/tables/state_data_sources.csv` | Downloads the raw files, records their URLs and hashes, and writes the source catalog (state x measure, publisher, coverage, status). `run.sh` runs it with `--catalog`, which only rewrites the source catalog (no downloads). `--check` re-checks files on disk (and manual exports' hashes); `--prune` drops manifest rows for files deleted by hand. |
| 1 | `01_clean_fsa.py` | FSA FAFSA completion archives | `data/derived/fsa_fafsa_hs.parquet` | One row per FSA record × class (2015–2026, all states). "<5" cells are missing with `*_lt5` flags. |
| 2 | `02_link_fsa_codes.py` | step 1, CCD and PSS directories | `fsa_school_codes.parquet` | Links pre-2021 FSA records (no school code) to NCES/PSS codes in tiers: exact, normalized, name only, year check, CCD/PSS exact/prefix/fuzzy, other year. |
| 3 | `03_build_fsa_school_panel.py` | steps 1–2, CCD directories | `fsa_school_panel.parquet` | Sums duplicate listings, gives each school a stable `school_id` across NCES ID changes, keeps the 15 study states. |
| 4 | `04_build_ccd_school_panel.py` | CCD files (directory, school characteristics, membership, lunch, staff), EDGE locale | `ccd_school_panel.parquet` | School × class characteristics for 2014-15 to 2024-25: grade-12 and total enrollment, race, FRL, teachers, school type, virtual status, locale. |
| 5 | `05_build_analysis_panel.py` | steps 3–4, `data/policy/state_mandates.csv`, `data/policy/co_grantee_schools.csv` | `policy_timing.parquet`, `analysis_panel.parquet`, `output/tables/sample_screens_by_state.csv` | First derives each state's policy timing: first covered class, reference class (e = −1), the two dose classes, post classes, and COVID / 2024 / preliminary flags. Then builds the public-school panel: completion rate (`fcr` = completions / grade-12 enrollment, capped at 1), dose, weight, controls, and the `f_*` screen flags. No rows are dropped. |
| 6 | `06_first_stage.py` | step 5 | `output/tables/first_stage_by_state.csv` | Estimates `fcr ~ dose×post + controls \| school + class` by state, weighted, clustered by school. Specs: `main` (no FRL control), `frl` (adds the FRL share), `deneault`, `clean_dose`, `common_window`. Colorado and Maryland are excluded. |

## Review (run by `run.sh` after step 7)

| Script | Reads | Writes | What it does |
|---|---|---|---|
| `state_files.py [STATES]` | state files in `data/raw/`, `ccd_school_panel.parquet`, `analysis_panel.parquet` | `output/tables/state_file_review.csv` | Content review before cleaning: one reader per state source turns the raw files into school rows; reports per class how many rows link to CCD by the state's school code and how many panel schools are covered. Findings are in `docs/source-notes.md`. `run.sh` runs it for all states; with `STATES` it prints only and writes nothing. |
| `explore/graduation_coverage.py` | state graduation files, EDFacts | `output/tables/graduation_coverage.csv` | Which sources have school 4-year graduation rates per state and class (run by `run.sh` before step 17). |

Columns of `state_file_review.csv` (one row per state × source × class):

| Column | Meaning |
|---|---|
| `n_rows` | School rows the reader found in the state's file for that class (district and state total rows left out) |
| `n_matched_ccd_same_year` | Of those, rows whose state school code matches a CCD school's code (`st_schid`, last segment) in the same class year |
| `n_matched_ccd_overall` | Rows matched in the same year or, failing that, by the same code in any CCD year (most recent) |
| `panel_schools` | Public schools in `analysis_panel.parquet` with grade-12 enrollment that class (the schools the first stage can use) |
| `panel_covered` | Of `panel_schools`, how many have a row in the state file |
| `graduates` | Sum of the file's graduate count over its school rows (blank if the file has no count) |

## Outcomes

| Step | Script | Reads | Writes | What it does |
|---|---|---|---|---|
| 7 | `07_build_state_outcomes.py` | state files in `data/raw/` (via `state_files.py`), `ccd_school_panel.parquet` | `data/derived/state_outcomes.parquet` | School × class college-going outcomes from the state files, linked to CCD by the state's school code. Every state: the published enrollment rate. Louisiana also: Deneault's `penroll` = enrollment rate × cohort graduation rate (bounds coded her way). |
| 8 | `08_reduced_form.py` | `analysis_panel.parquet`, `state_outcomes.parquet` (uses `06_first_stage.py`'s `sample`/`estimate`) | `data/derived/reduced_form_panel.parquet`, `output/tables/reduced_form_by_state.csv` | Merges the outcomes onto the panel (left join, one to one) and estimates the reduced form by state: enrollment rate on dose × post with the first stage's screens, controls, weights and clustering, on window classes that have outcome data; also the first stage on the same sample and their ratio, and how many first-stage schools the outcome requirement drops. Also the graduate-denominator specification (`grad_denom`: completion ÷ state graduate count, dose recomputed) with its own first stage (`output/tables/first_stage_grad_by_state.csv`) and a within-state consistency check of the graduate counts (`output/tables/graduate_denominator_check.csv`). |
| 9 | `09_summary_stats.py` | `reduced_form_panel.parquet` (uses step 8's `state_sample`) | `output/tables/summary_stats_{fs,rf}_by_state.csv`, `output/tables/summary_stats_{fs,rf}_by_dose_quartile.csv` | Pre-mandate school characteristics of the main first-stage (`_fs`) and reduced-form samples (unweighted means and SDs across schools), by state and by within-state dose quartile. |
| 10 | `10_export_tables.py` | the step 6, 8, 9, 11, 15, 16 and 17 CSVs, `data/policy/state_mandates.csv` | `output/tables/results_tables.html` | Formatted Tables 1A/1B (summary stats), 2 (first stage), 3 (reduced form), 4 (graduate denominator vs. baseline), 5 (dose off the COVID and 2024 classes), 6 (graduation rate), 7A-7F (heterogeneity: each state's θ, its pooled θ_k with the pooled average and a new state, and θ per absolute unit), 8 (first covered class) and 9 (mandate design) with SEs, stars and notes; no script uploads it; it can be uploaded to Google Drive by hand as a Google Doc. Run by `run.sh` after step 18. |
| 11 | `11_event_study.py` | `analysis_panel.parquet`, `state_outcomes.parquet` (uses step 8's `merge_outcomes`/`prepare`/`state_sample`) | `output/tables/event_study_by_state.csv`, `output/tables/event_study_pretrends.csv`, `output/figures/event_study_{fcr,enroll}.png`, `event_study_{fcr,enroll}_main.png` (grade-12 denominator alone), `event_study_la_in.png` (Louisiana and Indiana, both outcomes) | Event study by state for FAFSA completion and college enrollment: dose × class dummies (reference class e = −1 omitted) with the main spec's controls, weights, FE and clustering, on the main first-stage schools over all their classes; joint pre-trend Wald tests with and without the dose classes. |


## Pooling, heterogeneity and graduation

| Step | Script | Reads | Writes | What it does |
|---|---|---|---|---|
| 12 | `12_aggregation.R` | `first_stage_by_state.csv`, `reduced_form_by_state.csv`, `data/policy/state_mandates.csv` | `output/tables/pooling_hyper.csv`, `pooling_states.csv`, `pooling_loo.csv`, `pooling_covariates_joint.csv`, `output/figures/pooling_forest.png`, `pooling_covariates_joint.png` | Bayesian hierarchical pooling of the state estimates (Meager 2019), exact posterior in base R: average effect μ, spread across states σ_β, each state's pooled effect, predictions for a new state and for CT and PA, leave-one-state-out. Covariate model: four policy traits fit jointly with a ridge prior (completion-only policy, alternative aid application, districts must assist, staff can waive). Its functions are reused by steps 13, 16 and 18. |
| 13 | `13_baggr_check.R` (optional) | as step 12, `pooling_hyper.csv` | `output/tables/pooling_baggr_check.csv` | Refits step 12's main-prior models with baggr (Stan MCMC) and checks that every parameter matches. Skipped by `run.sh` if baggr is not installed. |
| 14 | `14_pooling_report.R` | the step 12, 13, 16 and 18 CSVs | `output/pooling_summary.md`, `output/pooling_summary.html` | Plain-language report of the pooling: model, priors, results, pooling metrics, heterogeneity (section 12), graduation (section 13), covariates (section 14). Run by `run.sh` last. |
| 15 | `15_heterogeneity.py` | `analysis_panel.parquet`, `state_outcomes.parquet`, CRDC, EDGE neighborhood poverty and geocodes, IPEDS (uses steps 8 and 11) | `data/derived/school_traits.parquet`, `output/tables/heterogeneity_by_state.csv`, `heterogeneity_pretrends.csv` | Within each state, a triple difference: dose × post × school trait Z (with class × Z), for FAFSA completion and college-going, on the common window. Z is above the state's median, per within-state SD, or per absolute unit (traits measured the same way in every state; not FRL). Pre-trend event study by median group. |
| 16 | `16_pool_heterogeneity.R` | `heterogeneity_by_state.csv` (uses step 12's functions) | `output/tables/pooling_heterogeneity.csv`, `pooling_heterogeneity_states.csv` | Pools b (effect at Z = 0) and θ (additional effect at Z = 1) across states, each with its own parent distribution and no state covariates (Meager 2019, Sec. V.A): μ, σ, a new state's prediction, and each state's shrunk estimate. |
| 17 | `17_graduation.py` | state graduation files (via `state_files.py`), EDFacts, `analysis_panel.parquet` (uses step 8) | `data/derived/graduation_rates.parquet`, `output/tables/graduation_by_state.csv`, `graduation_edfacts_check.csv`, `graduation_pretrends.csv` | The federal 4-year adjusted cohort graduation rate (ACGR) as an outcome on dose × post, by state; agreement with EDFacts; pre-trend event study. |
| 18 | `18_pool_graduation.R` | `graduation_by_state.csv` (uses step 12's functions) | `output/tables/pooling_graduation_hyper.csv`, `pooling_graduation_states.csv`, `pooling_graduation_loo.csv` | Pools the graduation estimates with step 12's model; its covariate model keeps the single completion-only-policy indicator. |
| 19 | `19_paper_stats.py` | `first_stage_by_state.csv`, `reduced_form_by_state.csv`, `pooling_hyper.csv`, `policy_traits.csv`, `data/policy/*.csv`, `fsa_school_panel.parquet`, `config.py` screens | `output/paper/stats/*.txt` | Every number quoted in the paper's sentences, one file each (`\stat{name}` in `paper/paper.qmd`). Run by `run.sh` after the reports, before the paper build. |

## Helper modules (imported, not run)

| Module | Used by | Contents |
|---|---|---|
| `config.py` | all | `ROOT`, `RAW`, `DERIVED`, `OUTPUT`, `STUDY_STATES`, `STATE_FIPS` |
| `sources.py` | step 0 | Registry of raw files by group (states `LA`, `IL`, `AL`, `TX`, `CO`, `CA`, `IN`, `NH`, `NE`, `OK`, `NY`, `NJ`, `CT`, `PA`; national `FSA`, `CCD`, `ACGR`, `ASSESS`, `EDGE`, `PSS`, `FED`), the source `CATALOG`, the HTTP helpers (retries, sessions, form posts), and the shared builders `scraped()` (files linked from landing pages, by filename pattern), `resolved()` (opaque links, by the filename the server sends), and `listed()` (fixed URL lists) |
| `state_files.py` | step 7 (also run as the review script, above) | Readers that turn each state's raw files into school rows (`la_college_enrollment`, `la_grad_rates`, ...), value parsing (`value`, `bound`, Deneault's `midpoint`), and `link` (state school code to CCD, same year then any year, with per-state code aliases) |
| `matching.py` | steps 2–4 | Name normalization and the strict fuzzy-match rule; `stable_ids`: one ID per school across NCES district moves |

## Notes

- The completion-rate denominator is CCD grade-12 enrollment, so the estimates from step 6 are preliminary until state graduate counts are added.
- The sample rules and control choices are recorded in `docs/DECISIONS.md`; variables are defined in `docs/codebook.md`.
- Tests for every step are in `tests/test_pipeline.py` (`uv run --locked pytest -q`).
