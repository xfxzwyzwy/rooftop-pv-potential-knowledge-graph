# -*- coding: utf-8 -*-
"""
CAMS水平面年总辐射查询算子
基于Basic_CAMS_Reader读取指定区域、指定年份的BHI和DHI，
计算GHI并汇总为水平面年总辐射量。
"""

from typing import Optional

from src.utils.calculator_base import register_operator, register_name_mapping
from Basic_CAMS_Reader import load_cams_data


@register_operator
def query_annual_solar_irradiance_on_horizontal_surface_from_cams(
    region: str,
    year: int = 2024,
) -> Optional[float]:
    """
    CAMS水平面年总辐射量查询。

    参数：
        region: 区域名称，如“上海市”。
        year: CAMS数据年份，默认2024。

    返回：
        annual_solar_irradiance_on_horizontal_surface:
            水平面年总辐射量，kWh/m²。

    说明：
        Basic_CAMS_Reader负责区域消歧、目录匹配、BHI/DHI读取及逐小时汇总。
        GHI = BHI + DHI；逐小时GHI单位为kWh/m² per hour，
        对全年逐小时GHI求和得到年总辐射量。
    """
    try:
        hourly_data, location_info = load_cams_data(
            region=region,
            year=year,
        )

        if hourly_data is None or location_info is None:
            print(
                f"⚠️ 未找到区域'{region}'、年份{year}对应的CAMS数据。"
            )
            return None

        if "GHI" not in hourly_data.columns:
            raise KeyError("CAMS逐小时数据中缺少GHI字段。")

        ghi = hourly_data["GHI"].astype(float)

        if ghi.isna().any():
            raise ValueError("CAMS逐小时GHI数据存在缺失值，停止计算。")

        expected_hours = 8784 if (
            year % 400 == 0 or (year % 4 == 0 and year % 100 != 0)
        ) else 8760

        if len(ghi) != expected_hours:
            raise ValueError(
                f"CAMS {year}年逐小时记录数应为{expected_hours}，"
                f"实际为{len(ghi)}。"
            )

        annual_solar_irradiance_on_horizontal_surface = float(ghi.sum())

        print(
            f"✓ CAMS水平面辐射查询成功：{region}；年份={year}；"
            f"年总辐射={annual_solar_irradiance_on_horizontal_surface:.1f} kWh/m²"
        )

        return round(annual_solar_irradiance_on_horizontal_surface, 1)

    except Exception as e:
        print(f"❌ CAMS水平面辐射查询失败：{e}")
        return None


register_name_mapping(
    "query_annual_solar_irradiance_on_horizontal_surface_from_cams",
    "query_annual_solar_irradiance_on_horizontal_surface_from_cams",
)
