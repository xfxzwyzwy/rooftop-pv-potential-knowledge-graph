# src/utils/path_utils.py
import os

def get_project_root():
    """获取项目根目录"""
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

def get_data_dir():
    """获取数据目录"""
    return os.path.join(get_project_root(), "data")

def get_input_dir():
    """获取输入目录"""
    return os.path.join(get_data_dir(), "input", "papers")

def get_output_dir():
    """获取输出目录"""
    return os.path.join(get_data_dir(), "output")

def get_extraction_dir():
    """获取实体提取输出目录"""
    return os.path.join(get_output_dir(), "extraction")

def get_knowledge_graph_dir():
    """获取知识图谱输出目录"""
    return os.path.join(get_output_dir(), "knowledge_graph")

def ensure_dir_exists(dir_path):
    """确保目录存在"""
    os.makedirs(dir_path, exist_ok=True)
    return dir_path

def get_prompts_dir():
    """获取prompts目录"""
    return os.path.join(get_project_root(), "prompts")

def get_preset_dir():
    """获取数据目录"""
    return os.path.join(get_project_root(), "preset")

def get_templates_dir():
    """获取模板目录"""
    return os.path.join(get_preset_dir(), "templates")