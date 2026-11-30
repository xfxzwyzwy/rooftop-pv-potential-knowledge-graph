"""
碳减排计算函数封装
基于年发电量计算CO2减排潜力
Generated at: 2025-01-04
"""

from src.utils.calculator_base import register_operator, register_name_mapping
from typing import Tuple
# 默认参数配置
DEFAULT_W_OM = 0.75   # OM因子权重
DEFAULT_W_BM = 0.25   # BM因子权重


@register_operator
def calculate_carbon_reduction_based_on_annual_electricity_generation(
        annual_electricity_generation: float,
        emission_factors: Tuple[float, float]
) -> float:
    """
    基于发电量的碳减排计算函数

    功能描述：
    根据光伏系统年发电量计算CO2减排潜力。
    计算公式：
        ERF_PV = EF_grid,OM,y × W_OM + EF_grid,BM,y × W_BM
        carbon_reduction = P_power × ERF_PV

    参数说明：
    annual_electricity_generation: 年发电量P_power，单位：kWh（必需参数）
    emission_factors:              排放因子元组 (om_factor, bm_factor)
                                       由 query_emission_factor_from_excel 返回
                                       单位：tCO₂/MWh（数值等价于kgCO₂/kWh）

    返回值说明：
    carbon_reduction：CO2减排量，单位：万吨
    """
    print(f"📊 接收到参数: 年发电量={annual_electricity_generation}kWh, 排放因子={emission_factors}")

    om_factor, bm_factor = emission_factors

    # 计算碳减排因子 ERF_PV
    erfpv = om_factor * DEFAULT_W_OM + bm_factor * DEFAULT_W_BM

    # 计算碳减排量
    carbon_reduction = annual_electricity_generation * erfpv / 1e7  # kg → 万吨

    # print(f"✓ 计算成功: CO2减排量={carbon_reduction:,.6f}万吨")
    return round(carbon_reduction, 2)


# 注册函数名称映射
register_name_mapping("calculate_carbon_reduction_based_on_annual_electricity_generation", "calculate_carbon_reduction_based_on_annual_electricity_generation")
