# State-specific FAFSA Completion Requirements on FAFSA Completion and College-Going Rates

How does a FAFSA graduation requirement affect FAFSA completion and college-going rates within each individual state, and how does aggregating the results between states impact the consistency of the FAFSA requirement effect? How do different implementation strategies or heterogeneity between states explain any difference in the FAFSA graduation requirement’s impact?


The paper is `paper/paper.pdf`, built from `paper/paper.qmd` by `bash run.sh` (see [Reproducing the project](#reproducing-the-project)).

## Setup

Tested on macOS with Python 3.13.11 (uv), R 4.5.2 (renv), Quarto 1.11.9 and TinyTeX (TeX Live 2026).

The project uses [uv](https://docs.astral.sh/uv/) for Python. Dependencies are listed in `pyproject.toml`, exact versions are locked in `uv.lock`, and the Python version is pinned in `.python-version`. Install uv (for example `brew install uv`), then from the repository root run:

```bash
uv sync --locked
```

Run every command from the repository root with `uv run --locked`. Shared paths are defined in `code/config.py`.

Step 4 also needs the system `unzip` command, which ships with macOS and most Linux systems (on Windows, use Git Bash or WSL). Several CCD Membership zips use Deflate64 compression, which Python's `zipfile` cannot read, so the script streams each file out of its zip with `unzip -p`.

### Paper tools

The paper is rendered with [Quarto](https://quarto.org/docs/get-started/) (tested 1.11.9), which needs a TeX distribution for PDF output. Install Quarto, then run `quarto check install`; if it reports `Tex: (not detected)`, run `quarto install tinytex` (tested TinyTeX v2026.12.04). Missing LaTeX packages are installed automatically on the first render. Neither `uv.lock` nor `renv.lock` installs these tools.

### R

The pooling steps use R (developed on 4.5.2). R packages are managed by [renv](https://rstudio.github.io/renv/), the R counterpart of uv: `renv.lock` records exact versions (like `uv.lock`), and packages install into a project library in `renv/library/` (like `.venv/`, not in Git). `.Rprofile` activates it whenever R starts in the repository root, and `.renvignore` keeps renv from scanning data, outputs, and reference files. Set it up once from the repository root:

```bash
Rscript -e 'renv::restore()'
```

renv installs itself the first time. Only the optional baggr check needs packages: `code/12_aggregation.R` (exact pooling) and `code/14_pooling_report.R` (summary) use base R only and run without the restore. Run R scripts from the repository root, e.g. `Rscript code/12_aggregation.R`.

`code/13_baggr_check.R` (optional, about 1.5 minutes) refits the pooling model with [baggr](https://github.com/wwiecek/baggr) (Wiecek & Meager), using MCMC through Stan, and checks it against the exact results. CRAN archived baggr on 2026-11-01 ("issues were not corrected in time"). The lockfile pins the last release, 0.8.2, and `renv::restore()` takes it from the CRAN archive and compiles it from source, which needs a C++ compiler (`xcode-select --install` on macOS) and several minutes. The lockfile pins its dependencies too (rstan 2.32.7, StanHeaders 2.39.1.1). `run.sh` skips this step when baggr is not installed. The package's vignettes (rendered HTML) are saved in `docs/references/baggr_0.8.2/`; start with `baggr.html`.

## Reproducing the project

Rebuild all results and the paper from the saved raw data, from the repository root:

```bash
bash run.sh
```

A full run took about 20 minutes on an Apple-silicon MacBook (2026-12-06), with the optional baggr check included; the raw data need about 12 GB of disk. `run.sh` stops at the first failing step. Its last steps write the numbers quoted in the paper (`code/19_paper_stats.py` → `output/paper/stats/*.txt`), render the paper (`cd paper && quarto render paper.qmd` → **`paper/paper.pdf`**), and run the tests. The paper reads every table (`\tbl{name}` → `output/paper/tables/name.tex`), figure (`\fig{name}` → `output/paper/figures/name.pdf`) and number from the analysis (`\stat{name}` → `output/paper/stats/name.txt`); none is typed into the paper source. Numbers that are quoted from other sources (cited in the text) are the exception.

Run the tests with `uv run --locked pytest -q`.

Raw data are not in Git. Obtain them first:

1. `uv run --locked python code/00_download_raw_data.py [GROUPS...]` downloads the files registered in `code/sources.py` (standard library only). Groups are states (`LA`, `IL`, `AL`, `TX`, `CO`, `CA`, `IN`, `NH`, `NE`, `OK`, `NY`, `NJ`, `CT`, `PA`) saved to `data/raw/<state>/`, and national sources (`FSA` FAFSA completion archives, `CCD` NCES school files, `ACGR` EDFacts graduation rates and `ASSESS` EDFacts high school proficiency, both via the Urban Institute, `EDGE` NCES school locations and locale codes, `PSS` NCES Private School Survey, `FED` CRDC, EDGE neighborhood poverty, and IPEDS directories) saved to `data/raw/US/`. Every run also writes `output/tables/state_data_sources.csv`, which lists each state x measure (graduates, graduation rate, ACT/SAT, college enrollment, ...), its publisher, coverage, and whether it is downloaded by script; Maryland is not scripted yet. New Hampshire's files are **manual browser exports** (its site blocks scripts): they are kept in `data/raw/NH/manual/`, checked by hash, and the export steps are in `docs/source-notes.md`; this is the only manual step in a rebuild. Two one-time manual steps came before scripting: Nebraska's CCPE file URL was found from a browser download's source metadata (the file itself is scripted), and Deneault's (2023) replication package was downloaded by hand from openICPSR (login required; about 2026-10-27, approximate; not in the manifest). See `docs/source-notes.md`. All groups together are about 12 GB (the sum of `bytes` in the manifest); allow that much free disk space. Finished files are skipped on rerun, so an interrupted download can be resumed with the same command. Each file's URL, access time, and SHA-256 hash are recorded in `data/raw/download_manifest.csv`, which is tracked in Git.
   - Leave the CCD zips as downloaded; do not extract them. Step 4 reads them directly (see Setup on `unzip`), and an extracted copy next to a zip can stop it with an error.
2. `bash run.sh` then rewrites the source catalog (no downloads) and runs every step from the saved raw files: steps 1–8 (clean FSA, link FSA school codes, build the FSA school panel, build the CCD school panel, build the policy timing and analysis panel, estimate the first stage, build the state college-going outcomes, merge them and estimate the reduced form), the state-file coverage review, summary statistics, event studies, pooling, heterogeneity, graduation, the HTML reports, the paper statistics, the paper, and the tests. Every table in `output/` and `paper/paper.pdf` are regenerated. `code/README.md` lists each script's inputs and outputs. Scripts in `code/explore/` are exploratory checks, not part of the analysis: `run.sh` runs only `code/explore/graduation_coverage.py`, a review that lists which sources have school graduation rates for each state and class (`output/tables/graduation_coverage.csv`). No later step reads it. The other two (`early_dose_vs_dose.py`, `graduate_ratio_event_time.py`) are run by hand and only print diagnostics. No table, figure, or number in the paper depends on them.

### Linking FSA records to NCES IDs

FSA's FAFSA completion files carry a School Code (the NCES ID for public schools, the PSS ID for private schools) only from the December 2022 file on, which covers the classes of 2021 and later. Earlier records (classes 2015–2020) give only the school's name, city, and state, so `code/02_link_fsa_codes.py` assigns them codes in tiers. Each tier applies only to records still unlinked:

1. **FSA's own coded records (2021+), same state:** exact name and city, then normalized name and city (case, punctuation, abbreviations such as SCH → SCHOOL), then normalized name in a different city.
2. **Check against the class's senior-year directory** (CCD for public schools, PSS for private schools). A school's name can carry a 2021+ code that belonged to another school at the time, for example after a merger. A code that the year's CCD lists under a clearly different name is replaced by the CCD school with the same name and city that year. A name that fits several FSA codes is linked to the one code present that year.
3. **CCD directory, then PSS directory, same state:** exact normalized name and city, then the FSA name as the start of the directory name in the same city (older FSA files cut long names short), then the same name in a different city, then a strict fuzzy name match within the city.
4. **Other pre-2021 classes:** the single code that the same name and city received in another class.

A name that leads to more than one code is not linked. From the name-only tier on, a link is also rejected if another record in the same class already holds the code or competes for it. `code/03_build_fsa_school_panel.py` then gives each school a stable `school_id`. A public school's NCES ID changes when it moves to a new district, so IDs in the same state that share the 5-digit school number, are never open in the same year, and have a matching name are treated as one school under the most recent ID. That script also adds unlinked second listings of a school (same class, city, and offered code, matching name) to that school and sums records by `school_id` and class. After linking, 98.3% (IL) to 99.98% (NH) of 2015–2020 completions in the study states are matched. The reasoning and the checks behind each tier are in `docs/DECISIONS.md` (2026-10-27 entries).

### Linking state school files to CCD

State outcome and graduate-count files are joined to the CCD school panel by each state's own school ID where the file has one (`code/state_files.py`, `link`), and by name otherwise (`name_codes`). The CCD directory serves as the crosswalk because it lists each school's state ID (`ST_SCHID`) next to its NCES ID. A state code is matched to the last segment of `ST_SCHID` in the same class year. If there is no match, the code's most recent CCD year is used, since states keep a school's code while CCD's `ST_SCHID` can change (for example, a charter that moves to a new LEA). A code shared by two CCD schools in the same year is not matched. Details and match rates per state are in `docs/source-notes.md` (each state's "School ID" row and "Linking" note); the coverage review is `output/tables/state_file_review.csv`.

| Linked by | States |
|---|---|
| State school ID = CCD `ST_SCHID` | LA, IL, AL, TX, CA, NH, NY, NJ |
| Name, within area | NE (county + district code + name), OK (county + name), IN (name + city; the 2024 file's IDOE numbers carried to earlier years by exact name), MD (district + name, 5 hand-checked aliases; excluded from the analysis) |

## Repository structure

| Directory | Purpose |
|---|---|
| `code/` | Scripts used to acquire, clean, analyze, and visualize data; `config.py` defines shared paths |
| `data/raw/` | Original source data, never edited; ignored by Git |
| `data/derived/` | Data created by the project's code, stored as Parquet; ignored by Git |
| `data/policy/` | Hand-entered requirement timing and design by state, and Colorado's grantee schools, each row with its source; tracked in Git (see `data/policy/README.md`) |
| `docs/` | `source-notes.md` (URL, download date, release, and filters for each source), `codebook.md` (variables), `DECISIONS.md` (consequential choices, newest first), `project-design.md` and `state-data-requirements.md` (design and data plan) |
| `output/` | Generated figures, tables, and other results |
| `paper/` | `paper.qmd` (paper source), `references.bib` (bibliography, Zotero export), `paper.pdf` (rendered by `run.sh`) |
| `tests/` | pytest tests |

Environment files (`pyproject.toml`, `uv.lock`, `.python-version`) and `run.sh` live at the root. `AGENTS.md` holds the rules for coding agents.

## Working practices

- Keep the `main` branch in a usable state.
- Use GitHub issues to record consequential tasks, questions, and decisions.
- Use short-lived branches to test important alternatives, then record the conclusion in the related issue.
- Commit small, coherent changes with descriptive messages.
- Never commit passwords, API keys, restricted data, or personally identifiable information.
- Update this README whenever the reproduction steps or directory structure change.
