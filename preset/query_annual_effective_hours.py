"""
年有效利用小时数查询函数封装
从Excel速查表查询光伏系统年有效利用小时数
Generated at: 2025-02-19
"""

from src.utils.calculator_base import register_operator, register_name_mapping
from src.utils.region_mapper import get_region_mapper
from typing import Union
import os

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(CURRENT_DIR, '..', 'data', 'basic')
PV_DATA_EXCEL_PATH = os.path.join(DATA_DIR, '中国光伏电站数据速查表.xlsx')
ADMIN_DIVISION_EXCEL_PATH = os.path.join(DATA_DIR, '行政区划.xlsx')


def _normalize_city_name(name: str) -> str:
    """
    标准化城市名称，去除常见后缀以匹配速查表中的城市列。

    示例：
        南京市 → 南京
        北京市 → 北京
        苏州   → 苏州（无变化）
    """
    if not name:
        return ""
    suffixes = ['省', '市', '自治区', '特别行政区', '地区', '州', '盟', '县', '区', '旗']
    name = name.strip()
    for suffix in suffixes:
        if name.endswith(suffix):
            return name[:-len(suffix)]
    return name


def _normalize_province_for_table(province: str) -> str:
    """
    将 RegionMapper 返回的省份名称转换为速查表"类别"列中的格式。

    速查表"类别"列格式说明：
        - 普通省份：保留原样，如"江苏省"、"黑龙江省"
        - 直辖市：统一写作"直辖市"
        - 自治区简写：内蒙古自治区→内蒙古，宁夏回族自治区→宁夏，
                      新疆维吾尔自治区→新疆，西藏自治区→西藏，
                      广西壮族自治区→广西省
    """
    mapping = {
        '北京市':           '直辖市',
        '上海市':           '直辖市',
        '天津市':           '直辖市',
        '重庆市':           '直辖市',
        '内蒙古自治区':     '内蒙古',
        '宁夏回族自治区':   '宁夏',
        '新疆维吾尔自治区': '新疆',
        '西藏自治区':       '西藏',
        '广西壮族自治区':   '广西省',
    }
    return mapping.get(province, province)


@register_operator
def query_annual_effective_hours(region: str) -> Union[float, None]:
    """
    年有效利用小时数查询函数

    功能描述：
    根据地区名称从光伏电站数据速查表查询年有效利用小时数。
    支持省/市/区县三级输入，区县级自动取所在市数据，省级取该省所有城市均值。

    参数说明：
        region: 地区名称（必需参数），支持省/市/区县，如"江苏省"、"南京市"、"玄武区"

    返回值说明：
        annual_effective_hours: 年有效利用小时数，单位：h；查询失败返回 None
    """
    import openpyxl

    print(f"📊 接收到参数: 区域={region}")

    # ------ 第一步：用 RegionMapper 标准化地名 ------
    mapper = get_region_mapper(excel_path=ADMIN_DIVISION_EXCEL_PATH)
    region_info = mapper.find(region)

    if not region_info:
        suggestions = mapper.suggest_alternatives(region)
        error_msg = f"⚠️ 未找到地区'{region}'"
        if suggestions:
            error_msg += f"，建议: {', '.join(suggestions[:3])}"
        print(error_msg)
        return None

    level    = region_info['level']
    province = region_info.get('province', '')
    city     = region_info.get('city', '')

    # ------ 第二步：确定查询目标 ------
    if level == 'county':
        target_city  = _normalize_city_name(city)
        lookup_level = 'city'
        # print(f"ℹ️  输入为区县'{region}'，定位到所在市'{city}'查询年有效利用小时数")
    elif level == 'city':
        target_city  = _normalize_city_name(city)
        lookup_level = 'city'
    else:
        target_city  = None
        lookup_level = 'province'
        # print(f"ℹ️  输入为省份'{region}'，将取该省所有城市均值")

    # ------ 第三步：读取速查表 ------
    wb = openpyxl.load_workbook(PV_DATA_EXCEL_PATH, read_only=True, data_only=True)
    ws = wb.active

    # 列索引：0=序号, 1=区域, 2=类别(省), 3=城市, 4=安装角度, 5=峰值日照时数, 6=年有效利用小时数
    matched_hours = []

    for row in ws.iter_rows(min_row=3, max_row=ws.max_row, values_only=True):
        if not row[3] or not isinstance(row[6], (int, float)):
            continue

        table_city     = str(row[3]).strip()
        table_category = str(row[2]).strip()
        annual_hours   = float(row[6])

        if lookup_level == 'city':
            if table_city == target_city:
                matched_hours.append(annual_hours)
                break
        else:
            target_category = _normalize_province_for_table(province)
            if table_category == target_category:
                matched_hours.append(annual_hours)

    wb.close()

    # ------ 第四步：返回结果 ------
    if not matched_hours:
        if lookup_level == 'city':
            print(f"❌ 速查表中未找到城市'{target_city}'，请确认城市名称是否在速查表覆盖范围内")
        else:
            print(f"❌ 速查表中未找到省份'{province}'对应的城市数据")
        return None

    if lookup_level == 'province':
        result = sum(matched_hours) / len(matched_hours)
        # print(f"✓ 省份均值计算完成: {province} → {len(matched_hours)} 个城市，"
        #       f"年有效利用小时数均值={result:.2f}h")
    else:
        result = matched_hours[0]
        # print(f"✓ 查询成功: {target_city} → 年有效利用小时数={result}h")

    return result


# 注册函数名称映射
register_name_mapping(
    "query_annual_effective_hours",
    "query_annual_effective_hours"
)
