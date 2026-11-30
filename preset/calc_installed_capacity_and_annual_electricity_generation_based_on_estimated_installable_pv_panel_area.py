# -*- coding: utf-8 -*-
"""
粗略面积路径的装机容量与年发电量联合计算算子。

基于粗略估算的可安装光伏板面积、组件转换效率和年太阳辐射量，
一次计算并返回系统装机容量与年发电量。

该算子不涉及具体光伏组件尺寸及组件排布。
"""

from typing import Dict

from src.utils.calculator_base import register_operator, register_name_mapping


@register_operator
def calculate_installed_capacity_and_annual_electricity_generation_based_on_estimated_installable_pv_panel_area(
        estimated_installable_pv_panel_area: float,
        annual_solar_irradiance_on_horizontal_surface: float,
        pv_module_conversion_efficiency: float,
        pv_system_performance_ratio:float = 0.8
) -> Dict[str, float]:
    """
    功能描述：
        基于粗略估算的可安装光伏板面积、水平面年太阳辐射量及组件转换效率，
        一次计算系统总装机容量和年发电量。

        适用于未获取具体光伏组件长、宽，且未进行组件排布的简化评估路径。

    参数说明：
        estimated_installable_pv_panel_area:
            粗略估算的可安装光伏板面积，单位：平方米（m²）。
            该面积不是通过具体组件尺寸和排布得到的精确面积。
        annual_solar_irradiance_on_horizontal_surface:
            水平面年太阳总辐射量，单位：kWh/m²。
        pv_module_conversion_efficiency:
            光伏组件在标准测试条件（STC）下的额定转换效率，
            使用0到1之间的小数表示，例如20%输入0.20。
        pv_system_performance_ratio:
            光伏系统性能比PR，默认采用0.8，用于年发电量估算。
    固定参数：
        standard_test_irradiance:
            标准测试条件下的太阳辐照度，固定为1000 W/m²，
            用于计算单位面积额定功率。

    返回值：
        {
            "installed_capacity": 系统总装机容量，单位：kW,
            "annual_electricity_generation": 年发电量，单位：kWh
        }

    计算公式：
        installed_capacity
            = estimated_installable_pv_panel_area
              × pv_module_conversion_efficiency
              × 1000 / 1000

        annual_electricity_generation
            = estimated_installable_pv_panel_area
              × annual_solar_irradiance_on_horizontal_surface
              × pv_module_conversion_efficiency
              × pv_system_performance_ratio
    """

    # ------------------------------------------------------
    # 1. 参数检查
    # ------------------------------------------------------
    if estimated_installable_pv_panel_area < 0:
        raise ValueError(
            "粗略估算的可安装光伏板面积不能小于0，"
            f"当前值：{estimated_installable_pv_panel_area} m²"
        )

    if annual_solar_irradiance_on_horizontal_surface < 0:
        raise ValueError(
            "水平面年太阳辐射量不能小于0，"
            f"当前值：{annual_solar_irradiance_on_horizontal_surface} kWh/m²"
        )

    if not 0 < pv_module_conversion_efficiency <= 1.0:
        raise ValueError(
            "光伏组件转换效率必须在(0, 1]范围内，"
            f"当前值：{pv_module_conversion_efficiency}。"
            "例如20%应输入0.20。"
        )

    # ------------------------------------------------------
    # 2. 固定参数
    # ------------------------------------------------------
    standard_test_irradiance = 1000.0  # W/m²

    print(
        "接收到参数："
        f"粗略估算的可安装光伏板面积="
        f"{estimated_installable_pv_panel_area} m²，"
        f"水平面年太阳辐射量="
        f"{annual_solar_irradiance_on_horizontal_surface} kWh/m²，"
        f"组件转换效率={pv_module_conversion_efficiency:.2%}"
    )

    # ------------------------------------------------------
    # 3. 计算装机容量
    # ------------------------------------------------------
    # 单位面积额定功率 = 转换效率 × STC辐照度（W/m²）
    # 面积（m²）× 单位面积额定功率（W/m²）= W
    # 除以1000转换为kW
    installed_capacity = (
        estimated_installable_pv_panel_area
        * pv_module_conversion_efficiency
        * standard_test_irradiance
        / 1000.0
    )

    # ------------------------------------------------------
    # 4. 计算年发电量
    # ------------------------------------------------------
    # 面积（m²）× 年辐射量（kWh/m²）× 效率 × PR = kWh
    annual_electricity_generation = (
        estimated_installable_pv_panel_area
        * annual_solar_irradiance_on_horizontal_surface
        * pv_module_conversion_efficiency
        * pv_system_performance_ratio
    )

    print(
        f"计算完成：装机容量={installed_capacity:.6f} kW，"
        f"年发电量={annual_electricity_generation:.6f} kWh"
    )

    # 两个结果由同一次算子调用产生，作为一组关联输出返回
    return {
        "installed_capacity": float(installed_capacity),
        "annual_electricity_generation": float(annual_electricity_generation)
    }


# ==========================================================
# 注册映射
# ==========================================================

register_name_mapping(
    "calculate_installed_capacity_and_annual_electricity_generation_based_on_estimated_installable_pv_panel_area",
    "calculate_installed_capacity_and_annual_electricity_generation_based_on_estimated_installable_pv_panel_area"
)
