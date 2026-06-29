"""
全球太阳能地图（GSA）数据处理函数 - PostGIS版本
用于从PostGIS数据库查询最佳倾斜面太阳辐射数据
标准化算子格式，与其他查询函数保持一致
"""

from src.utils.calculator_base import register_operator, register_name_mapping
import psycopg2
from psycopg2.extras import DictCursor
import numpy as np
from typing import Union, Optional
from config import get_config
from src.utils.region_mapper import get_region_mapper


def _get_db_config():
    """获取数据库配置"""
    return get_config()['postgis_db_config']


# 修改主查询函数
# ... 之前的 import 部分保持不变 ...

@register_operator
def query_optimal_tilt_angle_and_annual_solar_irradiance_on_optimal_tilted_surface_from_gsa(region: str) -> Optional[dict]:
    """
    GSA 太阳能资源综合查询（辐射量 + 最佳倾角）

    功能描述：
    从 PostGIS 数据库中同时提取指定区域的最佳倾斜面年总辐照量（GTI）和最佳安装倾角（OPTA）。
    通过合并查询，确保辐射数据与倾角数据在空间和逻辑上完全匹配。

    参数说明：
        region: 区域名称（如"江苏省"）

    返回值说明：
        返回字典，包含两个平铺的参数：
        - annual_solar_irradiance_on_optimal_tilted_surface: 年总辐照量 (kWh/m²)
        - optimal_pv_array_tilt_angle: 最佳安装倾角 (°)
    """
    db_config = _get_db_config()

    # 1. 地名消歧（保持你原有的逻辑）
    import os
    excel_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "行政区划.xlsx")
    mapper = get_region_mapper(excel_path=excel_path)
    region_info = mapper.find(region)

    if not region_info:
        return None

    # 根据级别选择表（保持你原有的逻辑）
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
            # --- 核心改动：一个 SQL 或 两个连续查询，确保取自同一个 region_name ---

            # A. 查询年总辐射量 (GTI)
            query_gti = f"SELECT (ST_SummaryStatsAgg(ST_Clip(g.rast, r.wkb_geometry, TRUE), 1, TRUE)).mean FROM GSA_GTI g, {admin_table} r WHERE r.\"{field_name}\" = %s AND ST_Intersects(g.rast, r.wkb_geometry)"
            cursor.execute(query_gti, (region_name,))
            res_gti = cursor.fetchone()

            # B. 查询最佳倾角 (OPTA)
            query_opta = f"SELECT (ST_SummaryStatsAgg(ST_Clip(g.rast, r.wkb_geometry, TRUE), 1, TRUE)).mean FROM gsa_opta g, {admin_table} r WHERE r.\"{field_name}\" = %s AND ST_Intersects(g.rast, r.wkb_geometry)"
            cursor.execute(query_opta, (region_name,))
            res_opta = cursor.fetchone()

            if not res_gti or not res_opta:
                print(f"⚠️ 区域'{region_name}'数据不完整")
                return None

            annual_total = float(res_gti['mean']) * 365.25
            optimal_tilt = float(res_opta['mean'])

            print(f"✓ GSA数据获取成功: {region_name} (辐射: {annual_total:.1f}, 倾角: {optimal_tilt:.1f}°)")

            # 🔥 这里的 Key 必须和知识图谱里的标准参数名完全一致
            return {
                'annual_solar_irradiance_on_optimal_tilted_surface': round(annual_total, 1),
                'optimal_pv_array_tilt_angle': round(optimal_tilt, 1)
            }

    except Exception as e:
        print(f"❌ GSA查询失败: {e}")
        return None
    finally:
        if conn: conn.close()


# 注册新函数
register_name_mapping("query_optimal_tilt_angle_and_annual_solar_irradiance_on_optimal_tilted_surface_from_gsa", "query_optimal_tilt_angle_and_annual_solar_irradiance_on_optimal_tilted_surface_from_gsa")