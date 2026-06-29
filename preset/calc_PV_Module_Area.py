"""
光伏模块面积计算算子集合
提供多种途径计算单块光伏组件的物理面积
"""
from src.utils.calculator_base import register_operator, register_name_mapping


@register_operator
def calculate_pv_module_area_from_dimensions(
        pv_module_length: float,
        pv_module_width: float
) -> float:
    """
    功能描述：基于光伏模块的物理长宽尺寸计算面积。
    参数说明：
    pv_module_length: 单个光伏模块长度，单位：米 (m)
    pv_module_width: 单个光伏模块宽度，单位：米 (m)
    返回值说明：
    pv_module_area: 单个光伏模块面积，单位：平方米 (m²)
    """
    return pv_module_length * pv_module_width


@register_operator
def calculate_pv_module_area_from_efficiency(
        pv_module_rated_power: float,
        pv_module_conversion_efficiency: float
) -> float:
    """
    功能描述：基于STC标准测试条件(1000 W/m²)，通过额定功率和转换效率反推光伏模块的面积。
    参数说明：
    pv_module_rated_power: 单个光伏模块额定功率，单位：瓦特 (W)
    pv_module_conversion_efficiency: 光伏模块转换效率 (小数形式)
    返回值说明：
    pv_module_area: 单个光伏模块面积，单位：平方米 (m²)
    """
    # 校验效率范围
    if pv_module_conversion_efficiency > 1.0:
        pv_module_conversion_efficiency = pv_module_conversion_efficiency / 100.0

    # STC条件下：功率 = 面积 * 1000 * 效率
    return pv_module_rated_power / (1000.0 * pv_module_conversion_efficiency)


register_name_mapping("calculate_pv_module_area_from_dimensions", "calculate_pv_module_area_from_dimensions")
register_name_mapping("calculate_pv_module_area_from_efficiency", "calculate_pv_module_area_from_efficiency")