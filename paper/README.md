# Paper

- `paper.qmd`: paper source (Quarto). Tables, figures and numbers are inserted from `output/paper/` with `\tbl`, `\fig` and `\stat` (defined in its header).
- `references.bib`: bibliography (Zotero BibTeX export); every entry is listed in the references.
- `paper.pdf`: the rendered paper. Rebuilt by `bash run.sh` from the repository root, or alone with `cd paper && quarto render paper.qmd` once `output/` is current.
