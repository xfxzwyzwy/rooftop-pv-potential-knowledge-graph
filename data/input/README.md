# Input Data Directory

This directory is reserved for local input files used by the knowledge graph construction workflow.

Place source papers for KDL construction under:

```text
data/input/papers/
```

The paper PDFs themselves are not tracked by Git. To process a paper, put the PDF in `data/input/papers/` and set `PDF_FILENAME` in `kg_Construction_main.py` to the corresponding filename.
