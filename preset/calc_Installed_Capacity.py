"""
装机容量潜力计算函数
基于光伏模块参数计算系统总装机容量
"""
from src.utils.calculator_base import register_operator, register_name_mapping
from typing import Optional


@register_operator
def calculate_installed_capacity_from_usable_area(
        usable_roof_area: float,
        pv_module_rated_power: float,
        pv_module_area: float,
) -> float:
    """
    功能描述：
    基于可用屋顶面积及光伏组件参数，估算系统总装机容量。
    通过屋顶可用面积除以单块组件面积得到可安装块数，再换算为千瓦级装机容量。

    参数说明：
    usable_roof_area: 可用屋顶总面积，单位：平方米 (m²)（必需参数）
    pv_module_rated_power: 单块光伏组件额定功率，单位：瓦 (W)（必需参数）
    pv_module_area: 单块光伏组件面积，单位：平方米 (m²)（必需参数）

    返回值说明：
    installed_capacity: 系统总装机容量，单位：千瓦 (kW)
    """
    print(
        f"📊 接收到参数: 可用屋顶面积={usable_roof_area}m², 组件额定功率={pv_module_rated_power}W, 组件面积={pv_module_area}m²")
    installed_capacity = (usable_roof_area / pv_module_area) * pv_module_rated_power / 1000
    return installed_capacity


@register_operator
def calculate_installed_capacity_from_installable_area(
        number_of_panels: int,
        pv_module_rated_power: float,

) -> float:
    """
    功能描述：
    基于实际可安装光伏板块数及组件额定功率，估算系统总装机容量。
    适用于已通过排布间距等约束计算得出可安装块数后的装机容量换算场景。

    参数说明：
    number_of_panels: 实际可安装的光伏板总块数，单位：块（必需参数）
    pv_module_rated_power: 单块光伏组件额定功率，单位：瓦 (W)（必需参数）

    返回值说明：
    installed_capacity: 系统总装机容量，单位：千瓦 (kW)
    """
    print(
        f"📊 接收到参数: 可安装光伏板块数={number_of_panels}块, 组件额定功率={pv_module_rated_power}W")
    installed_capacity = number_of_panels * pv_module_rated_power / 1000
    return installed_capacity


# ==========================================
# 4. 注册映射
# ==========================================
register_name_mapping("calculate_installed_capacity_from_usable_area", "calculate_installed_capacity_from_usable_area")
register_name_mapping("calculate_installed_capacity_from_installable_area",
                      "calculate_installed_capacity_from_installable_area")