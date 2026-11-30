"""
光伏模块面积计算算子
"""
from src.utils.calculator_base import register_operator, register_name_mapping


@register_operator
def calculate_single_pv_module_area_from_dimensions(
        pv_module_length: float,
        pv_module_width: float
) -> float:
    """
    功能描述：基于光伏模块的物理长宽尺寸计算面积。
    参数说明：
    pv_module_length: 单个光伏模块长度，单位：米 (m)
    pv_module_width: 单个光伏模块宽度，单位：米 (m)
    返回值说明：
    single_pv_module_area: 单个光伏模块面积，单位：平方米 (m²)
    """
    single_pv_module_area = pv_module_length * pv_module_width
    return single_pv_module_area


register_name_mapping("calculate_single_pv_module_area_from_dimensions", "calculate_single_pv_module_area_from_dimensions")