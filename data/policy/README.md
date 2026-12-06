# Policy inputs

Hand-entered from state statutes, regulations, and agency reports. No source publishes these facts as a downloadable table. Unlike `data/raw/` and `data/derived/`, they are tracked in Git. Each row cites its source in its own columns.

| File | One row per | Contents |
|---|---|---|
| `state_mandates.csv` | study state (15) | Requirement timing (first and last covered class, partial-rollout class), type, graduation consequence, opt-out and waiver, alternative aid application, district support duty, legal citation, link to the law, and source |
| `co_grantee_schools.csv` | Colorado Fund My Future grantee high school (11) | Grantee, school name, NCES ID, program launch, first covered class, and source |

- **Variables:** `docs/codebook.md` ("Policy inputs").
- **Sources:** `docs/source-notes.md` ("Policy sources"), with `docs/state_laws.pdf` and `docs/state_sources_audit.pdf`.
- **Read by:** `code/05_build_analysis_panel.py` (policy timing and dose classes), `code/12_aggregation.R` (requirement covariates, written to `output/tables/policy_traits.csv`), `code/10_export_tables.py` (Table 1 and the state-laws appendix table), `code/14_pooling_report.R`, and `code/19_paper_stats.py` (counts quoted in the paper).
- **Changes** to a row are recorded in `docs/DECISIONS.md`, and the pipeline is rerun with `bash run.sh`.
