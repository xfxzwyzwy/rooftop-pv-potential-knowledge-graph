"""
数据查询函数封装 - 使用地名标准化系统
包含从PostGIS空间数据库按行政区矢量查询代表纬度的函数
Generated at: 2026-11-21
说明：纬度用于光伏组件前后排间距计算（遮挡系数 tan(lat)）。
      取该行政区矢量范围的纬度中值 (ST_YMin + ST_YMax) / 2，
      该值恒落在区域纬度跨度内，不受凹形/飞地/临海面内点漂移影响，
      对 tan(lat) 这种平缓函数精度足够；几何矢量底表无需任何改动，直接复用。
"""
import sys
import os

current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, current_dir)
EXCEL_PATH = os.path.join(current_dir, "行政区划.xlsx")

from src.utils.calculator_base import register_operator, register_name_mapping
from typing import Union, Optional, List
import psycopg2
from psycopg2.extras import DictCursor
from config import get_config
from src.utils.region_mapper import get_region_mapper


def _get_db_config():
    """获取数据库配置"""
    return get_config()['postgis_db_config']


@register_operator
def query_latitude(region: str) -> float:
    """
    区域代表纬度查询函数

    功能描述：
    根据区域名称（省/市/县）在PostGIS空间数据库中定位对应的行政区划矢量，
    取该矢量范围的纬度中值作为代表纬度。纬度用于光伏组件前后排间距计算。
    复用 GSA 已在用的那块行政区划矢量底表（province/city/county，坐标系 4326），
    不依赖气象文件，不需要政府驻地坐标，底层矢量无需修正。

    参数说明：
    region: 区域名称（必需参数），省 / 市 / 县均可

    返回值说明：
    latitude：代表纬度，单位：度（WGS84）。
              取法为纬度中值 (ST_YMin + ST_YMax) / 2，恒落在该区域纬度跨度内。
    """
    print(f"📍 接收到参数: 区域={region}")

    # ========== 优先使用 step1 已消歧的 region_info ==========
    region_info = None

    try:
        if 'src.KGApplicationSteps.step3_path_execution' in sys.modules:
            step3_module = sys.modules['src.KGApplicationSteps.step3_path_execution']
            if hasattr(step3_module, '_current_parameter_registry'):
                registry = step3_module._current_parameter_registry
                if hasattr(registry, 'context') and registry.context:
                    region_info = registry.context.get('region_info')
                    # if region_info:
                        # print(f"✓ 使用 step1 已消歧的地区: {region_info['display_name']}")
    except Exception as e:
        print(f"⚠️  无法获取已消歧信息: {e}")

    if not region_info:
        print(f"⚠️  未找到已消歧信息，将重新查找地区: {region}")
        try:
            mapper = get_region_mapper(excel_path=EXCEL_PATH)
            from src.utils.region_disambiguator import RegionDisambiguator
            disambiguator = RegionDisambiguator(mapper)
            region_info = disambiguator.disambiguate(region)
            if not region_info:
                raise ValueError(f"❌ 地名消歧失败或用户取消: {region}")
        except Exception as e:
            print(f"❌ 地名标准化失败: {e}")
            raise

    # ========== 确定行政表与字段名（与建筑面积算子同一套映射） ==========
    if region_info['level'] == 'county':
        admin_table = 'county'
        field_name = '县级'
        standard_name = region_info['standard_name']
    elif region_info['level'] == 'city':
        if region_info.get('is_direct_city'):
            admin_table = 'province'
            field_name = '省'
        else:
            admin_table = 'city'
            field_name = '地级'
        standard_name = region_info['standard_name']
    elif region_info['level'] == 'province':
        admin_table = 'province'
        field_name = '省'
        standard_name = region_info['standard_name']
    else:
        raise ValueError(f"❌ 不支持的行政级别: {region_info['level']}")

    # ========== 数据库查询逻辑 ==========
    # 注：行政区矢量表(province/city/county)均为 GCS_WGS_1984(4326)，
    #     纬度中值直接对 wkb_geometry 取，无需坐标系转换，无需空间裁剪。
    db_config = _get_db_config()
    conn = None

    try:
        conn = psycopg2.connect(**db_config)

        query_sql = f"""
        SELECT (ST_YMin(a.wkb_geometry) + ST_YMax(a.wkb_geometry)) / 2.0 AS latitude
        FROM {admin_table} a
        WHERE a."{field_name}" = %s
        """

        with conn.cursor(cursor_factory=DictCursor) as cursor:
            cursor.execute(query_sql, (standard_name,))
            result = cursor.fetchone()

        if result and result['latitude'] is not None:
            latitude = float(result['latitude'])
            print(f"✓ 查询成功: {standard_name}（{admin_table}.{field_name}）纬度中值={latitude:.4f}°")
            return round(latitude, 4)
        else:
            raise ValueError(
                f"❌ 未在行政矢量表 '{admin_table}' 中找到区域 '{standard_name}'"
                f"（字段 {field_name}），无法取得代表纬度"
            )

    except Exception as e:
        print(f"❌ 查询代表纬度时发生错误: {e}")
        raise e

    finally:
        if conn:
            conn.close()


# 注册函数名称映射
register_name_mapping("query_latitude", "query_latitude")
