# src/utils/entity_processor.py
import re
from .entity_id_generator import generate_entity_id, get_entity_id_prefix


def add_entity_ids(llm_output, base_timestamp, extraction_type):
    """为LLM输出的实体添加唯一ID"""
    lines = llm_output.split('\n')
    processed_lines = []

    for line in lines:
        if line.strip().startswith('Node('):
            line = _process_node_line(line, base_timestamp, extraction_type)
        processed_lines.append(line)

    return '\n'.join(processed_lines)


def _process_node_line(line, base_timestamp, extraction_type):
    """处理单个Node行，添加ID"""
    # 适配单引号和列表两种格式
    match = re.search(r"labels=('([^']+)'|\[[^\]]+\])", line)

    if not match:
        return line

    labels_str = match.group(1)
    entity_type = _extract_entity_type(labels_str)

    if not entity_type:
        return line

    # 生成ID
    entity_id = _generate_id_for_entity(entity_type, base_timestamp)

    # 在Node中添加ID属性
    modified_line = line.replace('Node(labels=', f"Node(ID='{entity_id}',labels=")

    return modified_line


def _extract_entity_type(labels_str):
    """从labels字符串中提取实体类型"""
    # 处理列表格式: ['流程','地理']
    if labels_str.startswith('[') and labels_str.endswith(']'):
        try:
            labels_list = eval(labels_str)
            return labels_list[0] if labels_list else ''
        except:
            return ''

    # 处理单引号格式: '论文'
    return labels_str.strip("'")


def _generate_id_for_entity(entity_type, base_timestamp):
    """根据实体类型生成ID"""
    # 获取英文前缀
    entity_prefix = get_entity_id_prefix(entity_type)

    # 论文实体特殊处理
    is_paper = (entity_type == '论文')

    return generate_entity_id(entity_prefix, base_timestamp, is_paper=is_paper)