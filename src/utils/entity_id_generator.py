# src/utils/entity_id_generator.py
import random


def generate_entity_id(entity_type, base_timestamp, is_paper=False):
    """生成实体唯一ID"""
    if is_paper:
        return f"{entity_type}_{base_timestamp}"
    else:
        random_suffix = str(random.randint(0, 99999)).zfill(5)
        return f"{entity_type}_{base_timestamp}_{random_suffix}"


# 实体类型映射表
ENTITY_TYPE_MAPPING = {
    # 结论部分实体
    '论文': 'Paper',
    '区域': 'Region',
    '区域光伏': 'PVRegion',

    # 方法部分实体
    '方法': 'Method',
    '流程': 'Process',
    '通用模型': 'GeneralModel',
    '光伏模型': 'PVModel',
    '通用工具': 'GeneralTool',
    '光伏工具': 'PVTool',
    '数据': 'Data',
    '太阳能光伏电池': 'PVCell'
}


def get_entity_id_prefix(entity_type_cn):
    """获取实体ID前缀（英文）"""
    return ENTITY_TYPE_MAPPING.get(entity_type_cn, entity_type_cn)