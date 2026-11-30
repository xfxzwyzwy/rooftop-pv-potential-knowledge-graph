# -*- coding: utf-8 -*-
"""
CSWD水平面年总辐射查询算子
基于Basic_CSWD_Reader读取CSWD来源的CSWD逐小时数据，
汇总指定区域代表气象站的水平面年总辐射量。
"""

from typing import Optional

from src.utils.calculator_base import register_operator, register_name_mapping
from Basic_CSWD_Reader import load_epw_data


@register_operator
def query_annual_solar_irradiance_on_horizontal_surface_from_cswd(
    region: str,
) -> Optional[float]:
    """
    CSWD水平面年总辐射量查询。

    参数：
        region: 区域名称，如“上海市”“江苏省”。

    返回：
        annual_solar_irradiance_on_horizontal_surface:
            水平面年总辐射量，kWh/m²。

    说明：
        通过Basic_CSWD_Reader按照现有CSWD区域匹配规则查找CSWD来源站点文件。
        CSWD读取器中的GHI单位为kWh/m² per hour，逐小时累加得到年总量。
    """
    try:
        hourly_data, location_info = load_epw_data(region)

        if hourly_data is None or location_info is None:
            print(f"⚠️ 未找到区域'{region}'对应的CSWD数据。")
            return None

        if "GHI" not in hourly_data.columns:
            raise KeyError("CSWD逐小时数据中缺少GHI字段。")

        ghi = hourly_data["GHI"].astype(float)

        if ghi.isna().any():
            raise ValueError("CSWD逐小时GHI数据存在缺失值，停止计算。")

        if len(ghi) not in (8760, 8784):
            raise ValueError(
                f"CSWD逐小时记录数应为8760或8784，实际为{len(ghi)}。"
            )

        annual_solar_irradiance_on_horizontal_surface = float(ghi.sum())

        print(
            f"✓ CSWD水平面辐射查询成功：{region}；"
            f"站点={location_info.get('city', '未知')}；"
            f"年总辐射={annual_solar_irradiance_on_horizontal_surface:.1f} kWh/m²"
        )

        return round(annual_solar_irradiance_on_horizontal_surface, 1)

    except Exception as e:
        print(f"❌ CSWD水平面辐射查询失败：{e}")
        return None


register_name_mapping(
    "query_annual_solar_irradiance_on_horizontal_surface_from_cswd",
    "query_annual_solar_irradiance_on_horizontal_surface_from_cswd",
)
