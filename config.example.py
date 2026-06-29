import os

from src.utils.path_utils import *


def get_config():
    """Example public configuration.

    Copy this file to config.py for local use, then fill credentials through
    environment variables or a local .env file. Do not commit real secrets.
    """
    return {
        "project_root": get_project_root(),
        "data_dir": get_data_dir(),
        "preset_dir": get_preset_dir(),
        "input_dir": get_input_dir(),
        "output_dir": get_output_dir(),
        "extraction_dir": get_extraction_dir(),
        "knowledge_graph_dir": get_knowledge_graph_dir(),
        "prompts_dir": get_prompts_dir(),
        "ensure_dirs": [
            get_input_dir(),
            get_extraction_dir(),
            get_knowledge_graph_dir(),
        ],
        "dashscope_api_key": os.getenv("DASHSCOPE_API_KEY", ""),
        "doc_model": os.getenv("DOC_MODEL", "qwen-doc-turbo"),
        "doc_api_timeout": float(os.getenv("DOC_API_TIMEOUT", "300.0")),
        "extraction_model": os.getenv("EXTRACTION_MODEL", "qwen-turbo"),
        "extraction_temperature": float(os.getenv("EXTRACTION_TEMPERATURE", "0.1")),
        "extraction_max_tokens": int(os.getenv("EXTRACTION_MAX_TOKENS", "2000")),
        "embedding_model": os.getenv("EMBEDDING_MODEL", "text-embedding-v3"),
        "embedding_dimension": int(os.getenv("EMBEDDING_DIMENSION", "1024")),
        "neo4j_uri": os.getenv("NEO4J_URI", "bolt://localhost:7687"),
        "neo4j_database": os.getenv("NEO4J_DATABASE", "neo4j"),
        "neo4j_user": os.getenv("NEO4J_USER", "neo4j"),
        "neo4j_password": os.getenv("NEO4J_PASSWORD", ""),
        "skip_embedding_on_error": True,
        "postgis_db_config": {
            "host": os.getenv("POSTGIS_HOST", "localhost"),
            "database": os.getenv("POSTGIS_DATABASE", "test"),
            "user": os.getenv("POSTGIS_USER", "postgres"),
            "password": os.getenv("POSTGIS_PASSWORD", ""),
            "port": int(os.getenv("POSTGIS_PORT", "5432")),
        },
        "functional_zone_mapping_file": "EULUC-China_2_0.xlsx",
    }
