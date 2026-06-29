# GitHub Submission Preparation Audit

Audit date: 2026-06-29

This audit was prepared without deleting or modifying the original project files. Newly added helper files are `.gitignore`, `requirements.txt`, `.env.example`, `config.example.py`, `README.md`, `docs/data_availability.md`, `LICENSE`, `CITATION.cff`, and this report.

## High-priority actions before uploading

1. Do not upload the current `config.py` to a public repository.
   - It contains a DashScope API key and database passwords.
   - The added `.gitignore` ignores `config.py`.
   - Use `config.example.py` as the public template and keep real credentials only locally.

2. Do not upload the full `data/postgis/` directory directly to GitHub.
   - The project folder is about 10.5 GB.
   - `data/postgis/` alone is about 10.0 GB.
   - Several individual files exceed GitHub's normal 100 MB file limit, including `data/postgis/Jiangsu/jiangsu.gpkg` at about 3.6 GB and `data/postgis/Jiangsu.rar` at about 1.2 GB.
   - Recommended alternatives: GitHub Releases, Zenodo, Figshare, OSF, institutional repository, or Git LFS if the journal accepts it.

3. Check copyright status of PDFs before public release.
   - `data/input/papers/` appears to contain article PDFs.
   - `data/basic/RAGFlow/` also contains source PDFs.
   - These may be copyrighted even if they are useful for reproducing the pipeline.
   - The added `.gitignore` excludes these folders by default.

## Files and folders that are likely redundant for GitHub

These should normally be excluded from version control rather than deleted from your local copy:

- `__pycache__/`
- `preset/__pycache__/`
- `src/__pycache__/`
- `src/KGApplicationSteps/__pycache__/`
- `src/KGConstructionSteps/__pycache__/`
- `src/utils/__pycache__/`
- all `*.pyc` files
- `.idea/`, especially `.idea/workspace.xml`
- `output/`
- `data/output/`
- `output/rooftop_pv_research - 副本.xlsx`
- `data/postgis/Jiangsu/Suzhou.shp.DESKTOP-8OD89NM.15908.15988.sr.lock`
- archive files such as `data/postgis/*.rar`

The `.pyc` cache contains many compiled files whose source files are no longer present, for example:

- `__pycache__/execution_engine_delete.cpython-310.pyc`
- `__pycache__/pipeline_runner.cpython-310.pyc`
- `preset/__pycache__/annual_energy_output.cpython-310.pyc`
- `src/KGConstructionSteps/__pycache__/step5_knowledge_fusion.cpython-310.pyc`
- `src/utils/__pycache__/deepseek_client.cpython-310.pyc`

These are strong signs of historical/deprecated code artifacts, but they are compiled cache files and should simply be ignored.

## Files that may be old versions and need manual confirmation

I did not delete or modify these. Please confirm whether they are still needed:

- `kg_Application_main.py`
- `kg_Application_main_method.py`
- `kg_Application_main_conclusion.py`
- `src/utils/keyword_preprocessor.py`
- `src/utils/keyword_preprocessor1.py`
- `data/output/txt_to_flowchart_standalone.py`
- `data/output/operators/*_updated.txt` alongside non-updated versions

The naming suggests version evolution or experiment-specific variants. Keep them if the paper references these modes; otherwise document which entry point is canonical.

## Files commonly expected but previously missing

Added:

- `.gitignore`
- `requirements.txt`
- `.env.example`
- `config.example.py`
- `README.md`
- `docs/data_availability.md`
- `LICENSE`
- `CITATION.cff`

Still recommended:

- Add DOI information to `CITATION.cff` after the article DOI is available.

## Detected Python dependencies

The added `requirements.txt` contains the third-party packages detected from imports:

- `dashscope`
- `numpy`
- `openai`
- `openpyxl`
- `pandas`
- `playwright`
- `psycopg2-binary`
- `py2neo`
- `pypinyin`
- `requests`

If you used a managed environment such as Anaconda, consider exporting exact versions before final publication.

## Sanity checks performed

- Counted project files and major file types.
- Checked large files and folder sizes.
- Searched for likely secrets and credentials.
- Parsed Python files with `ast.parse`; no syntax failures were detected.
- Checked common GitHub preparation files; root-level `.gitignore`, `requirements.txt`, and public config template were missing before this audit.
