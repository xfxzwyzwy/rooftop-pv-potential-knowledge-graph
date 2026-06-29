"""
数据查询函数封装 - 使用地名标准化系统
包含从PostGIS数据库查询建筑面积的函数
Generated at: 2025-11-04
Updated at: 2026-01-13 - 集成RegionMapper地名标准化系统
Updated at: 2026-01-14 - 添加降级查询策略 + 使用step1已消歧信息
Updated at: 2026-02-20 - 直接读area字段 + 精确匹配跳过空间比对 + 动态获取建筑表坐标系统一转4326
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


def _get_fallback_building_tables(region_info: dict) -> List[str]:
    """
    生成降级查询的建筑表名列表

    策略：
    1. 县级 → 尝试county拼音表 → city拼音表 → province拼音表
    2. 市级 → 尝试city拼音表 → province拼音表

    示例：
    - 北京朝阳区: [building_chaoyang, building_beijing]
    - 长春朝阳区: [building_chaoyang, building_changchun, building_jilin]
    - 苏州市: [building_suzhou, building_jiangsu]

    参数:
        region_info: RegionMapper.find()返回的地区信息

    返回:
        按优先级排序的建筑表名列表
    """
    tables = []

    # 1. 县级：先尝试县拼音
    if region_info['level'] == 'county':
        county_pinyin = region_info.get('pinyin_county')
        if county_pinyin:
            tables.append(f"building_{county_pinyin}")

    # 2. 市级（包括县级降级到市）
    if region_info['level'] in ['county', 'city']:
        city_pinyin = region_info.get('pinyin_city')
        if city_pinyin and f"building_{city_pinyin}" not in tables:
            tables.append(f"building_{city_pinyin}")

    # 3. 省级（最终降级）
    province_pinyin = region_info.get('pinyin_province')
    if province_pinyin and f"building_{province_pinyin}" not in tables:
        tables.append(f"building_{province_pinyin}")

    return tables


def _table_exists(cursor, table_name: str) -> bool:
    """检查表是否存在"""
    cursor.execute("""
        SELECT EXISTS (
            SELECT FROM information_schema.tables 
            WHERE table_schema = 'public' 
            AND table_name = %s
        )
    """, (table_name,))
    return cursor.fetchone()[0]


# ===================== 0220新增：检查area字段是否存在 =====================
def _check_area_column_exists(cursor, table_name: str) -> None:
    """
    检查建筑表是否包含预存的area字段。
    area字段不存在则直接报错，避免后续执行到一半才发现问题。
    """
    cursor.execute("""
        SELECT EXISTS (
            SELECT FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = %s
              AND column_name = 'area'
        )
    """, (table_name,))
    if not cursor.fetchone()[0]:
        raise ValueError(
            f"❌ 建筑表 '{table_name}' 中不存在 'area' 字段，请检查数据表结构"
        )
# ========================================================================


# ===================== 0220新增：动态获取建筑表SRID =====================
def _get_building_srid(cursor, table_name: str) -> int:
    """
    从geometry_columns视图动态读取建筑表的坐标系SRID。
    建筑物数据来源多样，坐标系不统一，必须动态获取后再做转换。
    """
    cursor.execute("""
        SELECT srid FROM geometry_columns
        WHERE f_table_schema = 'public'
          AND f_table_name = %s
          AND f_geometry_column = 'wkb_geometry'
    """, (table_name,))
    row = cursor.fetchone()
    if row is None:
        raise ValueError(
            f"❌ 无法从geometry_columns获取建筑表 '{table_name}' 的坐标系，"
            f"请确认该表已正确注册空间元数据"
        )
    return row[0]
# ========================================================================


# ===================== 0220新增：判断建筑表是否精确匹配目标区域 =====================
def _is_exact_match(region_info: dict, building_table: str) -> bool:
    """
    判断找到的建筑表是否与查询目标区域精确对应。

    精确匹配：建筑表恰好覆盖目标区域，无需行政边界裁剪，直接SUM即可。
    非精确匹配：使用了上级行政区的表（降级），需要空间裁剪。

    示例：
    - 查南京市，找到 building_nanjing → True  → 直接SUM
    - 查海淀区，找到 building_beijing → False → 需空间裁剪
    """
    level = region_info['level']
    if level == 'county':
        exact_table = f"building_{region_info.get('pinyin_county', '')}"
    elif level == 'city':
        exact_table = f"building_{region_info.get('pinyin_city', '')}"
    elif level == 'province':
        exact_table = f"building_{region_info.get('pinyin_province', '')}"
    else:
        return False
    return building_table == exact_table
# ========================================================================


@register_operator
def query_total_building_roof_area(
        region: str,
        functional_zone_type: Union[int, list, None] = None
) -> float:
    """
    区域建筑屋顶面积查询函数

    功能描述：
    从PostGIS数据库查询指定区域和功能区类型的建筑物总面积。
    直接读取预存area字段求和；精确匹配时跳过空间比对；
    降级匹配时使用空间裁剪，建筑物几何统一转4326与行政区/功能区对齐。

    参数说明：
    region: 区域名称（必需参数）
    functional_zone_type: 功能区类型，如3表示工业区，可以是单个值或列表[3,4]（可选参数，默认为None表示所有类型）

    返回值说明：
    total_building_roof_area：建筑物屋顶总面积，单位：平方米
    """
    print(f"📊 接收到参数: 区域={region}, 功能区类型={functional_zone_type}")
    if isinstance(functional_zone_type, str) and functional_zone_type.strip().lower() in ("null", "none", ""):
        functional_zone_type = None

    # ========== 优先使用 step1 已消歧的 region_info ==========
    region_info = None

    try:
        if 'src.KGApplicationSteps.step3_path_execution' in sys.modules:
            step4_module = sys.modules['src.KGApplicationSteps.step3_path_execution']
            if hasattr(step4_module, '_current_parameter_registry'):
                registry = step4_module._current_parameter_registry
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

    # print(f"🔍 地名标准化:")
    # print(f"   输入: {region_info.get('input', region)}")
    # print(f"   省: {region_info.get('province', 'N/A')}")
    # print(f"   市: {region_info.get('city', 'N/A')}")
    # if region_info.get('county'):
    #     print(f"   县: {region_info['county']}")

    candidate_tables = _get_fallback_building_tables(region_info)
    print(f"🔍 建筑表查询策略: {' → '.join(candidate_tables)}")

    # ========== 数据库查询逻辑 ==========
    db_config = _get_db_config()
    conn = None

    try:
        conn = psycopg2.connect(**db_config)

        # 确定行政表和字段名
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
            raise ValueError(f"不支持的行政级别: {region_info['level']}")

        # 处理功能区类型条件
        if functional_zone_type is None:
            class_condition = "TRUE"
            class_display = "所有类型"
        elif isinstance(functional_zone_type, (list, tuple)):
            class_condition = f"e.class IN ({','.join(map(str, functional_zone_type))})"
            class_display = f"类型{list(functional_zone_type)}"
        else:
            class_condition = f"e.class = {functional_zone_type}"
            class_display = f"类型{functional_zone_type}"

        admin_geom_field = 'wkb_geometry'

        with conn.cursor(cursor_factory=DictCursor) as cursor:

            # 找到第一个存在的建筑表
            building_table = None
            for candidate_table in candidate_tables:
                if _table_exists(cursor, candidate_table):
                    building_table = candidate_table
                    print(f"✓ 找到建筑表: {building_table}")
                    break
                else:
                    print(f"⏭️  跳过不存在的表: {candidate_table}")

            if not building_table:
                raise ValueError(f"❌ 所有候选建筑表都不存在: {candidate_tables}")

            # 0220修改：检查area字段，不存在直接报错，不再用ST_Area实时计算
            _check_area_column_exists(cursor, building_table)

            # 0220修改：动态获取建筑表SRID，建筑数据坐标系五花八门不能硬编码
            building_srid = _get_building_srid(cursor, building_table)
            # print(f"📐 建筑表坐标系: EPSG:{building_srid}")

            # 0220修改：判断是否精确匹配（决定是否需要空间裁剪）
            exact_match = _is_exact_match(region_info, building_table)


            '''注：行政区(admin)和功能区(euluc_china)均为 GCS_WGS_1984(4326)，
                建筑物坐标系不定，统一 ST_Transform(b.wkb_geometry, 4326) 对齐。
                面积直接读预存 area 字段，不再用 ST_Area 实时计算。'''
            if exact_match and functional_zone_type is None:
                # --------------------------------------------------------
                # 路径1：精确匹配 + 无功能区限制
                # 建筑表恰好对应目标区域，直接SUM，无需任何空间运算
                # --------------------------------------------------------
                query_sql = f"SELECT SUM(area) AS total_area FROM {building_table}"
                cursor.execute(query_sql)

            elif exact_match and functional_zone_type is not None:
                # --------------------------------------------------------
                # 路径2：精确匹配 + 有功能区限制
                # 无需行政边界裁剪，只需与功能区做空间比对。
                # 0220修改：建筑物转4326与euluc_china(4326)对齐，不假设坐标系一致
                # --------------------------------------------------------
                query_sql = f"""
                SELECT SUM(b.area) AS total_area
                FROM {building_table} b
                WHERE EXISTS (
                    SELECT 1 FROM euluc_china e
                    WHERE {class_condition}
                      AND ST_Intersects(
                          ST_Transform(b.wkb_geometry, 4326),
                          e.wkb_geometry
                      )
                )
                """
                cursor.execute(query_sql)

            else:
                # --------------------------------------------------------
                # 路径3：降级匹配（使用父级行政区表）
                # 需要用行政边界裁剪出目标区域内的建筑物。
                # 0220修改：
                #   - admin/euluc均为4326，临时表直接用原始几何，去掉原来的ST_Transform(...,4527)
                #   - 建筑物统一转4326对齐，替代原来的ST_Transform(b.wkb_geometry, ST_SRID(a.geom))
                #   - SUM(b.area)替代原来的SUM(ST_Area(ST_Transform(b.wkb_geometry, 4527)))
                #   - query_sql去掉冗余的JOIN admin表（临时表已包含目标范围，一次intersects足够）
                # --------------------------------------------------------

                # 确保临时表干净
                cursor.execute("DROP TABLE IF EXISTS temp_union_functional")

                if functional_zone_type is None:
                    # 0220修改：admin已是4326，直接union，无需ST_Transform
                    create_temp_sql = f"""
                    CREATE TEMPORARY TABLE temp_union_functional AS
                    SELECT ST_Union(a.{admin_geom_field}) AS union_geom
                    FROM {admin_table} a
                    WHERE a."{field_name}" = %s
                    """
                else:
                    # 0220修改：admin和euluc均为4326，直接union，无需ST_Transform
                    create_temp_sql = f"""
                    CREATE TEMPORARY TABLE temp_union_functional AS
                    SELECT ST_Union(e.wkb_geometry) AS union_geom
                    FROM euluc_china e, {admin_table} a
                    WHERE {class_condition}
                      AND a."{field_name}" = %s
                      AND ST_Intersects(e.wkb_geometry, a.{admin_geom_field})
                    """

                # 0220修改：建筑物转4326与临时表对齐；SUM(b.area)读预存字段
                query_sql = f"""
                SELECT SUM(b.area) AS total_area
                FROM {building_table} b, temp_union_functional uf
                WHERE ST_Intersects(
                    ST_Transform(b.wkb_geometry, 4326),
                    uf.union_geom
                )
                """

                cursor.execute(create_temp_sql, (standard_name,))
                cursor.execute(query_sql)

            result = cursor.fetchone()

            # 清理临时表（路径1/2不存在也无妨）
            try:
                cursor.execute("DROP TABLE IF EXISTS temp_union_functional")
            except Exception:
                pass

            if result and result['total_area'] is not None:
                total_building_roof_area = float(result['total_area'])
                # print(f"✓ 查询成功: {standard_name} {class_display}")
                # print(f"  总面积: {total_building_roof_area:,.2f} 平方米")
                # print(f"  使用建筑表: {building_table}")
                return round(total_building_roof_area, 2)
            else:
                print(f"⚠️ 未找到匹配的建筑物: {standard_name} {class_display}")
                return 0.0

    except Exception as e:
        print(f"❌ 查询建筑面积时发生错误: {e}")
        try:
            if conn:
                with conn.cursor() as cleanup_cursor:
                    cleanup_cursor.execute("DROP TABLE IF EXISTS temp_union_functional")
        except Exception:
            pass
        raise e

    finally:
        if conn:
            conn.close()


# 注册函数名称映射
register_name_mapping("query_total_building_roof_area", "query_total_building_roof_area")
