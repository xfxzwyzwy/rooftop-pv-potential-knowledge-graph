"""
年发电量计算函数封装
基于等效满负荷小时法计算光伏年发电量
Generated at: 2025-01-04
"""

from src.utils.calculator_base import register_operator, register_name_mapping

@register_operator
def calculate_annual_electricity_generation_based_on_installed_capacity(
        installed_capacity: float,
        annual_effective_hours: float
) -> float:
    """
    基于等效满负荷小时法的年发电量计算函数

    功能描述：
    根据装机容量和日有效发电小时计算光伏系统年发电量。
    计算公式：
        Annual Energy Yield = Installed Capacity × Annual Effective Hours

    参数说明：
    installed_capacity: 装机容量，单位：kW（必需参数）
    annual_effective_hours:  年有效利用小时数，单位：h（必需参数）

    返回值说明：
    annual_electricity_generation: 年发电量，单位：kWh
    """
    print(f"📊 接收到参数: 装机容量={installed_capacity}kW, 年有效利用小时数={annual_effective_hours}h")

    annual_electricity_generation = installed_capacity * annual_effective_hours


    # print(f"✓ 计算成功: 年发电量={annual_electricity_generation / 1000000:,.2f}GWh")
    return round(annual_electricity_generation, 2)


# 注册函数名称映射
register_name_mapping("calculate_annual_electricity_generation_based_on_installed_capacity", "calculate_annual_electricity_generation_based_on_installed_capacity")
