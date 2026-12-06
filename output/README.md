# Output

Store generated figures, tables, and other results here. Do not edit generated output by hand.

- `tables/*.csv`: results by state and model (steps 6-18; columns in `docs/codebook.md`).
- `paper/`: everything the paper (`paper/paper.qmd`) reads, nothing else:
  - `paper/tables/*.tex`: each formatted table as a LaTeX `tabular` (`code/10_export_tables.py`); the same tables,
    with notes, are in `tables/results_tables.html`.
  - `paper/figures/*.pdf`: the figures (vector; no title in the image).
  - `paper/stats/*.txt`: each number quoted in the paper's text, formatted (`code/19_paper_stats.py`).
- `figures/*.png`: the same figures for quick viewing and `pooling_summary.md`.
