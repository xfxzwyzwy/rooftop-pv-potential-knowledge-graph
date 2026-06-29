"""
年发电量计算函数--香港2013
基于公式(13): annual_electricity_generation = A_act × G_optimal × η_stc × λ
"""

from src.utils.calculator_base import register_operator, register_name_mapping
from typing import Union, Optional


# ==========================================
# 1. 核心计算逻辑（私有函数，不注册为图谱算子）
# ==========================================
def _core_calculate_annual_electricity_generation(
        annual_solar_irradiance: float,
        pv_module_conversion_efficiency: float,
        pv_system_performance_ratio: float,
        effective_area: float,
        # installable_pv_panel_area: Optional[float] = None,
        # usable_roof_area: Optional[float] = None
) -> float:
    # 1. 确定使用的有效面积
    # if installable_pv_panel_area is not None and installable_pv_panel_area > 0:
    #     effective_area = installable_pv_panel_area
    # elif usable_roof_area is not None and usable_roof_area > 0:
    #     effective_area = usable_roof_area
    # else:
    #     raise ValueError("❌ 必须提供可安装光伏模块面积或可利用屋顶面积之一")


    # 2. 参数有效性检查（注意：如果原文有解析字典的逻辑，请加在这里，此处简化为已提取出float）
    if not (0 < pv_module_conversion_efficiency <= 1.0):
        raise ValueError(f"❌ 转换效率必须在(0, 1]范围内，当前值: {pv_module_conversion_efficiency}")

    if not (0 < pv_system_performance_ratio <= 1.0):
        raise ValueError(f"❌ 性能比必须在(0, 1]范围内，当前值: {pv_system_performance_ratio}")

    # 3. 公式(13) 计算
    annual_electricity_generation = (
                effective_area * annual_solar_irradiance * pv_module_conversion_efficiency * pv_system_performance_ratio)

    return annual_electricity_generation


# ==========================================
# 2. 算子 A：短路径（直接基于“可用屋顶面积”）
# ==========================================
@register_operator
def calculate_annual_electricity_generation_from_usable_area(
        usable_roof_area: float,
        annual_solar_irradiance_on_horizontal_surface: float,
        pv_module_conversion_efficiency: float,
        pv_system_performance_ratio: float
) -> float:
    """
    功能描述：基于可利用屋顶面积，快速估算年潜在发电量。

    参数说明：
    usable_roof_area: 可利用屋顶面积，单位：平方米 (m²)
    annual_solar_irradiance_on_horizontal_surface: 最佳倾角下的年总太阳辐射，单位：千瓦时每平方米 (kWh/m²)
    pv_module_conversion_efficiency: 光伏模块转换效率 (小数形式)
    pv_system_performance_ratio: 系统性能比 (小数形式),默认0.8

    返回值说明：
    annual_electricity_generation: 年发电量，单位：千瓦时 (kWh)
    """
    print(
        f"📊 接收到参数: 可利用屋顶面积={usable_roof_area}m², 年辐射量={annual_solar_irradiance_on_horizontal_surface}kWh/m², 转换效率={pv_module_conversion_efficiency}, 性能比={pv_system_performance_ratio}")
    return _core_calculate_annual_electricity_generation(
        effective_area=usable_roof_area,
        annual_solar_irradiance=annual_solar_irradiance_on_horizontal_surface,
        pv_module_conversion_efficiency=pv_module_conversion_efficiency,
        pv_system_performance_ratio=pv_system_performance_ratio
    )


# ==========================================
# 3. 算子 B：长路径（基于精细的“可安装光伏模块面积”）
# ==========================================
@register_operator
def calculate_annual_electricity_generation_from_installable_area(
        installable_pv_panel_area: float,
        annual_solar_irradiance_on_optimal_tilted_surface: float,
        pv_module_conversion_efficiency: float,
        pv_system_performance_ratio: float
) -> float:
    """
    功能描述：基于计算出的可安装光伏模块真实面积，精确估算年潜在发电量。

    参数说明：
    installable_pv_panel_area: 可安装光伏模块面积，单位：平方米 (m²)
    annual_solar_irradiance_on_optimal_tilted_surface: 最佳倾角下的年总太阳辐射，单位：千瓦时每平方米 (kWh/m²)
    pv_module_conversion_efficiency: 光伏模块转换效率 (小数形式)
    pv_system_performance_ratio: 系统性能比 (小数形式),默认值是0.8

    返回值说明：
    annual_electricity_generation: 年发电量，单位：千瓦时 (kWh)
    """
    print(
        f"📊 接收到参数: 可安装光伏模块面积={installable_pv_panel_area}m², 年辐射量={annual_solar_irradiance_on_optimal_tilted_surface}kWh/m², 转换效率={pv_module_conversion_efficiency}, 性能比={pv_system_performance_ratio}")
    return _core_calculate_annual_electricity_generation(
        effective_area=installable_pv_panel_area,
        annual_solar_irradiance=annual_solar_irradiance_on_optimal_tilted_surface,
        pv_module_conversion_efficiency=pv_module_conversion_efficiency,
        pv_system_performance_ratio=pv_system_performance_ratio
    )


# ==========================================
# 4. 注册映射
# ==========================================
register_name_mapping("calculate_annual_electricity_generation_from_usable_area",
                      "calculate_annual_electricity_generation_from_usable_area")
register_name_mapping("calculate_annual_electricity_generation_from_installable_area",
                      "calculate_annual_electricity_generation_from_installable_area")