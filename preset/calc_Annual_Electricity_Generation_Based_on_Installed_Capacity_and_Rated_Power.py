"""
年发电量计算算子：基于装机容量、倾斜面年太阳辐射量和系统性能比。

替代原有“装机容量 × 年有效利用小时数”算子，不再依赖 annual_effective_hours。
计算基础：IEC 61724-1 中的参考产出 Y_r = H_POA / G_STC
及性能比 PR = Y_f / Y_r，故 E = P_installed × H_POA / G_STC × PR。
"""

from src.utils.calculator_base import register_operator, register_name_mapping


@register_operator
def calculate_annual_electricity_generation_based_on_installed_capacity_and_rated_power(
        installed_capacity: float,
        annual_solar_irradiance_on_optimal_tilted_surface: float,
        pv_system_performance_ratio:float = 0.8
) -> float:
    """
    基于装机容量及倾斜面年太阳辐射量估算光伏系统年发电量（固定PR模型）。

    计算公式：
        annual_electricity_generation = installed_capacity
            × (annual_solar_irradiance_on_optimal_tilted_surface / G_STC)
            × pv_system_performance_ratio

    参数说明：
        installed_capacity: 装机容量（STC额定直流容量），单位：kW，必需。
        annual_solar_irradiance_on_optimal_tilted_surface:
            最佳倾斜面年太阳总辐射量，单位：kWh/m²，必需。
        pv_system_performance_ratio: 系统性能比，取值(0, 1]，必需。
            应与采用的辐射量及发电系统边界保持一致。

    内置常数：
        G_STC = 1.0 kW/m²（STC参考辐照度）。

    返回值说明：
        annual_electricity_generation: 年发电量，单位：kWh。

    注意：
        该算子不单独进行逐时温度/风速修正，温度及其他系统损失由PR统一反映。
        若改用P2/P3逐时温度模型，则PR应排除已显式计算的温度损失。
    """
    if not 0 < pv_system_performance_ratio <= 1:
        raise ValueError(f"❌ 系统性能比必须在0-1之间，当前值: {pv_system_performance_ratio}")
    if not (installed_capacity > 0):
        raise ValueError(f"❌ 装机容量必须大于0，当前值: {installed_capacity}")
    if not (annual_solar_irradiance_on_optimal_tilted_surface >= 0):
        raise ValueError(
            "❌ 倾斜面年太阳总辐射量不能为负，当前值: "
            f"{annual_solar_irradiance_on_optimal_tilted_surface}"
        )

    reference_irradiance_stc = 1.0  # kW/m²
    annual_electricity_generation = (
        installed_capacity
        * (annual_solar_irradiance_on_optimal_tilted_surface / reference_irradiance_stc)
        * pv_system_performance_ratio
    )
    

    print(
        "📊 接收到参数: "
        f"装机容量={installed_capacity}kW, "
        "最佳倾斜面年太阳辐射量="
        f"{annual_solar_irradiance_on_optimal_tilted_surface}kWh/m², "
        f"系统性能比={pv_system_performance_ratio}"
    )
    return round(annual_electricity_generation, 2)


register_name_mapping(
    "calculate_annual_electricity_generation_based_on_installed_capacity_and_rated_power",
    "calculate_annual_electricity_generation_based_on_installed_capacity_and_rated_power"
)
