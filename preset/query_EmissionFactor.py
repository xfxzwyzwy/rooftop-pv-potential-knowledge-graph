"""
排放因子查询函数封装
从Excel查询区域电网CO2基准线排放因子
Generated at: 2025-02-19
"""

from src.utils.calculator_base import register_operator, register_name_mapping
from src.utils.region_mapper import get_region_mapper
from typing import Tuple, Union
import os

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(CURRENT_DIR, '..', 'data', 'basic')
EMISSION_FACTOR_EXCEL_PATH = os.path.join(DATA_DIR, '2024年中国区域电网CO2基准线排放因子.xlsx')
ADMIN_DIVISION_EXCEL_PATH = os.path.join(DATA_DIR, '行政区划.xlsx')


def _normalize_province_name(province: str) -> str:
    if not province:
        return ""
    return str(province).strip()


@register_operator
def query_emission_factor_from_excel(region: str) -> Union[Tuple[float, float], None]:
    """
    排放因子查询函数

    功能描述：
    根据区域名称查询对应区域电网的OM和BM排放因子。
    支持省/市/区县三级输入，市级和区县级自动定位到所属省份查询。

    参数说明：
        region: 区域名称（必需参数），如"河北省"、"石家庄市"、"长安区"

    返回值说明：
        emission_factors: (om_factor, bm_factor) 元组
                          OM因子和BM因子，单位：tCO₂/MWh（数值等价于kgCO₂/kWh）
                          查询失败返回 None
    """
    import openpyxl

    print(f"📊 接收到参数: 区域={region}")

    mapper = get_region_mapper(excel_path=ADMIN_DIVISION_EXCEL_PATH)
    region_info = mapper.find(region)

    if not region_info:
        suggestions = mapper.suggest_alternatives(region)
        error_msg = f"⚠️ 未找到地区'{region}'"
        if suggestions:
            error_msg += f"，建议: {', '.join(suggestions[:3])}"
        print(error_msg)
        return None

    province = _normalize_province_name(region_info['province'])

    # if region_info['level'] in ['city', 'county']:
        # print(f"ℹ️  输入为{region_info['level']}'{region}'，定位到所属省份'{province}'查询排放因子")

    wb = openpyxl.load_workbook(EMISSION_FACTOR_EXCEL_PATH, read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]

    for row in ws.iter_rows(min_row=3, max_row=ws.max_row, values_only=True):
        grid_name, covered_regions, om_val, bm_val = row[0], row[1], row[2], row[3]

        if not covered_regions or not isinstance(om_val, (int, float)):
            continue

        covered_list = [p.strip() for p in str(covered_regions).replace('、', ',').split(',')]
        if province in covered_list:
            emission_factors = (float(om_val), float(bm_val))
            # print(f"✓ 排放因子查询成功: {province} → {grid_name}")
            # print(f"   OM因子={emission_factors[0]} tCO₂/MWh, BM因子={emission_factors[1]} tCO₂/MWh")
            wb.close()
            return emission_factors

    wb.close()
    print(f"❌ 未找到省份'{province}'对应的区域电网排放因子")
    return None


# 注册函数名称映射
register_name_mapping(
    "query_emission_factor_from_excel",
    "query_emission_factor_from_excel"
)
