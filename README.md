# Executable Knowledge Graph-Driven Rooftop Photovoltaic Potential Assessment

This repository provides the implementation associated with the study **"An Executable Knowledge Graph-Driven Method for Rooftop Photovoltaic Potential Assessment"**. The code supports the construction and application of an executable knowledge graph for rooftop photovoltaic (PV) potential assessment.

The system represents assessment knowledge through two complementary graph components:

- **Knowledge Description Layer (KDL)**: a semantic knowledge layer that integrates literature, assessment methods, and published research conclusions. It supports Retrieval-Augmented Generation (RAG) for reusing existing methodological knowledge and conclusion knowledge.
- **Operator Computation Graph (OCG)**: an executable computation graph composed of operator functions, parameters, and parameter-transfer relationships. It supports Computation-Augmented Generation (CAG) for dynamic path generation, operator orchestration, and multi-path assessment.

Together, these components enable natural-language interaction, literature-based knowledge retrieval, extensible operator integration, and traceable multi-path computation for regional rooftop PV potential assessment.

## Repository Structure

- `preset_Layer_Construction.py`: imports the preset layer into Neo4j from `data/preset/preset_ER.txt`. This script is intended for initial knowledge graph construction and clears the existing Neo4j database before importing the preset layer.
- `kg_Construction_main.py`: constructs the KDL from a specified paper. It summarizes the selected article, extracts method and conclusion knowledge, imports the extracted graph, and fuses it into the knowledge graph.
- `operator_Layer_Construction_and_Update.py`: constructs and updates the operator layer. It supports both batch parsing of all preset operator files and incremental parsing of a specified operator file, enabling extensible updates to the OCG.
- `kg_Application_main_method.py`: implements the RAG pipeline for querying existing assessment methods stored in the KDL.
- `kg_Application_main_conclusion.py`: implements the RAG pipeline for querying published assessment conclusions stored in the KDL.
- `kg_Application_main.py`: implements the CAG pipeline for reasoning-based assessment and multi-path computation over the OCG.
- `src/KGConstructionSteps/`: step-wise implementation of KDL construction, including summarization, information extraction, graph import, and knowledge fusion.
- `src/KGApplicationSteps/`: step-wise implementation of the CAG workflow, including keyword matching, path generation, path execution, and summary generation.
- `src/utils/`: shared utilities for graph operations, embedding generation, entity processing, path management, and result visualization.
- `preset/`: executable query and calculation operators used by the OCG.
- `prompts/`: prompt templates used for literature summarization, information extraction, keyword matching, and answer generation.
- `data/`: local data directory. Source papers for KDL construction should be placed under `data/input/papers/`; large files, generated outputs, and paper PDFs are excluded from normal Git tracking by `.gitignore`.

## Environment Requirements

Install the Python dependencies:

```bash
pip install -r requirements.txt
```

If flowchart rendering is required, install Playwright browser binaries:

```bash
playwright install
```

The workflow requires access to:

- a DashScope-compatible LLM and embedding service;
- a Neo4j database for the knowledge graph;
- a PostGIS/PostgreSQL database for geospatial query operators.

## Configuration

Do not commit real credentials.

1. Copy `config.example.py` to `config.py`.
2. Fill in the required API key and database connection parameters locally.
3. Keep `config.py` and `.env` out of version control. They are ignored by `.gitignore`.

The public configuration template is provided in `config.example.py`, and environment-variable placeholders are listed in `.env.example`.

## Knowledge Graph Construction Workflow

### 1. Construct the preset layer

Run this step when constructing the knowledge graph for the first time:

```bash
python preset_Layer_Construction.py
```

This script imports the predefined entity-relation file `data/preset/preset_ER.txt` into Neo4j. It clears the existing database before import, so it should be used with caution.

### 2. Construct the KDL from literature

Specify the target PDF filename in `kg_Construction_main.py`. The PDF should be placed under `data/input/papers/`, which corresponds to the local input-paper directory configured by `src/utils/path_utils.py`.

```bash
python kg_Construction_main.py
```

The pipeline performs paper summarization, method/conclusion information extraction, graph import, and knowledge fusion. The detailed construction steps are implemented in `src/KGConstructionSteps/`.

### 3. Construct or update the operator layer

Batch mode parses all operator files in `preset/`:

```bash
python operator_Layer_Construction_and_Update.py
```

Incremental mode parses a specified operator file and adds its extracted content to the knowledge graph:

```bash
python operator_Layer_Construction_and_Update.py calc_Carbon_Reduction.py
```

This supports extensible OCG updates by allowing new query or computation operators to be incorporated after the initial graph construction.

## Knowledge Graph Application Workflow

### Query existing assessment methods with RAG

```bash
python kg_Application_main_method.py
```

This pipeline retrieves assessment processes, models, tools, and data resources from the KDL and uses an LLM to generate a method-oriented answer.

### Query existing research conclusions with RAG

```bash
python kg_Application_main_conclusion.py
```

This pipeline retrieves published regional rooftop PV assessment conclusions from the KDL and generates a conclusion-oriented answer.

### Perform reasoning-based assessment with CAG

```bash
python kg_Application_main.py
```

This pipeline maps a natural-language query to target and conditional parameters, generates feasible computation paths from the OCG, executes the corresponding operators, and summarizes the multi-path assessment results. The detailed implementation is provided in `src/KGApplicationSteps/`.

## Data Availability

Large geospatial files, generated outputs, and source PDFs are intentionally excluded from normal Git tracking. See `docs/data_availability.md` for the recommended data-sharing strategy and local data organization notes.

## Citation

If you use this repository, please cite it using the metadata in `CITATION.cff`.

## License

This project is released under the MIT License. See `LICENSE` for details.
