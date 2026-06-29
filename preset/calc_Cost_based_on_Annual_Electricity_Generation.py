"""
发电成本计算函数封装
基于年发电量和年利用小时数计算光伏系统发电成本
Generated at: 2025-02-19
"""

from src.utils.calculator_base import register_operator, register_name_mapping

@register_operator
def calculate_cost_based_on_annual_electricity_generation(
        annual_electricity_generation: float,
        lcoe: float
) -> float:
    """
    基于年发电量的发电成本计算函数

    功能描述：
    根据光伏系统年发电量和年利用小时数，从LCOE估算表插值查询度电成本，
    计算该系统的年发电总成本。

    计算公式：
        annual_cost = annual_electricity_generation × lcoe

    参数说明：
        annual_electricity_generation: 年发电量，单位：kWh（必需参数）
        lcoe:                          平准化度电成本，单位：元/kWh（必需参数）

    返回值说明：
        annual_cost: 年发电成本，单位：元
    """
    print(f"📊 接收到参数: 年发电量={annual_electricity_generation}kWh, LCOE={lcoe}元/kWh")

    annual_cost = annual_electricity_generation * lcoe

    # print(f"✓ 计算成功: 年发电成本={annual_cost:,.2f}元")
    return round(annual_cost, 2)


# 注册函数名称映射
register_name_mapping(
    "calculate_cost_based_on_annual_electricity_generation",
    "calculate_cost_based_on_annual_electricity_generation"
)
