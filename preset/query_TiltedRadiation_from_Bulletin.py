"""
最佳斜面总辐照量查询函数封装
从xlsx文件查询最佳倾斜面总辐照量数据
Generated at: 2025-01-04
"""

from src.utils.calculator_base import register_operator, register_name_mapping
from typing import Union
import pandas as pd
import os
from src.utils.region_mapper import get_region_mapper

# xlsx文件路径
CURRENT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'basic')
TILTED_XLSX_PATH = os.path.join(CURRENT_DIR, '最佳倾斜面总辐照量.xlsx')

# 加载数据（跳过前5行元数据，第6行为表头）
TILTED_DATA = pd.read_excel(TILTED_XLSX_PATH, skiprows=5)


def _normalize_province_name(province: str) -> str:
    """
    标准化省份名称，去除常见后缀

    示例：
        北京市 → 北京
        江苏省 → 江苏
        内蒙古自治区 → 内蒙古
    """
    if not province:
        return ""

    province = str(province).strip()

    # 去除常见后缀
    suffixes = ['省', '市', '自治区', '特别行政区']
    for suffix in suffixes:
        if province.endswith(suffix):
            return province[:-len(suffix)]

    return province


@register_operator
def query_annual_solar_irradiance_on_optimal_tilted_surface_from_bulletin(region: str) -> Union[float, None]:
    """
    最佳斜面总辐照量查询函数

    功能描述：
    根据省份或城市名称查询固定式光伏发电最佳倾斜面总辐照量数据。
    支持输入地级市名称，自动返回所属省份的辐照量数据。

    参数说明：
    region: 地区名称（必需参数）

    返回值说明：
        annual_solar_irradiance_on_optimal_tilted_surface:最佳倾斜面总辐照量，单位：kWh/m²
    """
    print(f"📊 接收到参数: 区域={region}")

    # 地名标准化
    mapper = get_region_mapper(excel_path="行政区划.xlsx")
    region_info = mapper.find(region)

    if not region_info:
        suggestions = mapper.suggest_alternatives(region)
        error_msg = f"⚠️ 未找到地区'{region}'"
        if suggestions:
            error_msg += f"，建议: {', '.join(suggestions[:3])}"
        print(error_msg)
        return None

    # 获取省份名
    province = region_info['province']

    # 标准化省份名后再查询
    province_normalized = _normalize_province_name(province)
    match = TILTED_DATA[TILTED_DATA['省份'].apply(_normalize_province_name) == province_normalized]
    if not match.empty:
        annual_solar_irradiance_on_optimal_tilted_surface = match.iloc[0]['最佳倾斜面总辐照量']
        return float(annual_solar_irradiance_on_optimal_tilted_surface)

    print(f"⚠️ xlsx数据中未找到省份'{province}'的记录")
    return None


# 注册函数名称映射
register_name_mapping("query_annual_solar_irradiance_on_optimal_tilted_surface_from_bulletin", "query_annual_solar_irradiance_on_optimal_tilted_surface_from_bulletin")
