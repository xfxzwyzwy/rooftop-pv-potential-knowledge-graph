# Data Availability Notes

Some local files in this project are too large, generated, or potentially copyright-sensitive for normal GitHub version control.

## Excluded by `.gitignore`

- `data/postgis/`: large geospatial datasets and archives. This folder is about 10 GB locally, and several files exceed GitHub's normal 100 MB per-file limit.
- `data/input/papers/`: local source article PDFs used by `kg_Construction_main.py`. The directory is kept in the repository through a README file, but PDF contents are ignored by Git.
- `data/basic/RAGFlow/`: source PDFs used for retrieval or reference. Confirm redistribution permissions before public release.
- `data/output/` and `output/`: generated run outputs.

## Recommended Distribution

For reproducibility, host required datasets separately and link them from the paper and repository. Suitable options include:

- Zenodo
- Figshare
- OSF
- Institutional repository
- GitHub Releases for smaller non-source artifacts
- Git LFS only if the journal and repository workflow explicitly accept it

## Suggested Documentation for Final Release

Before publication, add:

- Dataset names and versions.
- Download URLs or DOIs.
- Checksums for large files.
- Expected local folder layout after download.
- Any licensing or redistribution restrictions.
