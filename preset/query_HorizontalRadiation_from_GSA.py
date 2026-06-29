"""
全球太阳能地图（GSA）数据处理函数 - PostGIS版本
用于从PostGIS数据库查询水平面总辐射数据
标准化算子格式，与其他查询函数保持一致
"""

from src.utils.calculator_base import register_operator, register_name_mapping
import psycopg2
from psycopg2.extras import DictCursor
from typing import Optional
from config import get_config
from src.utils.region_mapper import get_region_mapper


def _get_db_config():
    """获取数据库配置"""
    return get_config()['postgis_db_config']


@register_operator
def query_annual_solar_irradiance_on_horizontal_surface_from_gsa(region: str) -> Optional[float]:
    """
    GSA 水平面总辐照量查询

    功能描述：
    从 PostGIS 数据库中提取指定区域的水平面年总辐照量（GHI）。

    参数说明：
        region: 区域名称（如"江苏省"）

    返回值说明：
        annual_solar_irradiance_on_horizontal_surface: 水平面年总辐照量 (kWh/m²)
    """
    db_config = _get_db_config()

    # 1. 地名消歧
    import os
    excel_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "行政区划.xlsx")
    mapper = get_region_mapper(excel_path=excel_path)
    region_info = mapper.find(region)

    if not region_info:
        return None

    # 根据级别选择表
    if region_info['level'] == 'county':
        admin_table, field_name = 'county', '县级'
    elif region_info['level'] == 'city':
        admin_table, field_name = ('province', '省') if region_info['is_direct_city'] else ('city', '地级')
    else:
        admin_table, field_name = 'province', '省'

    region_name = region_info['standard_name']

    conn = None
    try:
        conn = psycopg2.connect(**db_config)
        with conn.cursor(cursor_factory=DictCursor) as cursor:
            query_ghi = f"SELECT (ST_SummaryStatsAgg(ST_Clip(g.rast, r.wkb_geometry, TRUE), 1, TRUE)).mean FROM gsa_ghi g, {admin_table} r WHERE r.\"{field_name}\" = %s AND ST_Intersects(g.rast, r.wkb_geometry)"
            cursor.execute(query_ghi, (region_name,))
            res_ghi = cursor.fetchone()

            if not res_ghi:
                print(f"⚠️ 区域'{region_name}'数据不完整")
                return None

            annual_solar_irradiance_on_horizontal_surface = float(res_ghi['mean']) * 365.25

            print(f"✓ GSA数据获取成功: {region_name} (水平面辐射: {annual_solar_irradiance_on_horizontal_surface:.1f} kWh/m²)")

            return round(annual_solar_irradiance_on_horizontal_surface, 1)

    except Exception as e:
        print(f"❌ GSA查询失败: {e}")
        return None
    finally:
        if conn: conn.close()


# 注册函数
register_name_mapping("query_annual_solar_irradiance_on_horizontal_surface_from_gsa", "query_annual_solar_irradiance_on_horizontal_surface_from_gsa")
