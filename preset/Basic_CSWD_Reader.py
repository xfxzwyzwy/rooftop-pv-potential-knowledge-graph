"""
CSWD气象数据解析器
负责CSWD文件的查找、读取和解析
所有函数均不注册，仅供其他模块调用
Generated at: 2025-01-10
Updated at: 2026-01-14 - 使用step1已消歧的region_info
"""

import os
import re
import glob
import pandas as pd
from typing import Optional, Dict, Tuple
from src.utils.region_mapper import get_region_mapper
from src.utils.region_disambiguator import RegionDisambiguator

current_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'basic')
EXCEL_PATH = os.path.join(current_dir, "行政区划.xlsx")
# CSWD文件夹默认路径
# DEFAULT_CSWD_FOLDER = r"D:\CommonIndex\Pipeline\data\basic\CSWD"
DEFAULT_CSWD_FOLDER = os.path.join(current_dir, "CSWD")

def find_epw_file(region: str, epw_folder: str = DEFAULT_CSWD_FOLDER) -> Optional[str]:
    """
    智能查找CSWD文件

    参数：
        region: 区域名称，如"北京"、"江苏省"、"海淀区"
        epw_folder: 文件夹路径

    返回：
        CSWD文件完整路径，如果未找到返回None
    """
    if not os.path.exists(epw_folder):
        print(f"⚠️ CSWD文件夹不存在: {epw_folder}")
        return None

    # ========== 🔥 优先使用 step1 已消歧的 region_info ==========
    region_info = None
    
    # 尝试从 step4 的 ParameterRegistry 获取 context
    try:
        import sys
        if 'src.KGApplicationSteps.step3_path_execution' in sys.modules:
            step4_module = sys.modules['src.KGApplicationSteps.step3_path_execution']
            if hasattr(step4_module, '_current_parameter_registry'):
                registry = step4_module._current_parameter_registry
                if hasattr(registry, 'context') and registry.context:
                    region_info = registry.context.get('region_info')
                    if region_info:
                        print(f"✓ 使用 step1 已消歧的地区: {region_info['display_name']}")
    except Exception as e:
        pass  # 静默失败，继续尝试其他方式

    # 如果没有已消歧的信息，重新查找
    if not region_info:
        print(f"⚠️ 未找到已消歧信息，将重新查找地区: {region}")
        mapper = get_region_mapper(excel_path=EXCEL_PATH)
        disambiguator = RegionDisambiguator(mapper)
        
        # 使用消歧器（会处理用户交互）
        region_info = disambiguator.disambiguate(region)
        
        if not region_info:
            print(f"⚠️ 地名消歧失败或用户取消")
            return None

    # 确定搜索的拼音（优先级：市 > 省）
    search_pinyins = []  # 可能的拼音列表，按优先级排序
    
    if region_info['level'] == 'county':
        # 县级：先尝试市拼音，再尝试省拼音
        if region_info.get('pinyin_city'):
            search_pinyins.append((region_info['pinyin_city'], '市级'))
        if region_info.get('pinyin_province'):
            search_pinyins.append((region_info['pinyin_province'], '省级'))
    elif region_info['level'] == 'city':
        # 市级：先尝试市拼音，再尝试省拼音
        if region_info.get('pinyin_city'):
            search_pinyins.append((region_info['pinyin_city'], '市级'))
        # if region_info.get('pinyin_province'):
        #     search_pinyins.append((region_info['pinyin_province'], '省级'))
    else:
        # 省级：只用省拼音
        if region_info.get('pinyin_province'):
            search_pinyins.append((region_info['pinyin_province'], '省级'))

    if not search_pinyins:
        print(f"⚠️ 无法获取'{region}'的拼音信息")
        return None

    # print(f"ℹ️  查找CSWD文件: {region_info['standard_name']}")
    # print(f"   搜索策略: {' → '.join([f'{p}({t})' for p, t in search_pinyins])}")

    # 获取所有CSWD文件
    epw_files = glob.glob(os.path.join(epw_folder, "*.epw"))
    if not epw_files:
        print(f"⚠️ CSWD文件夹中没有找到.epw文件")
        return None

    # 🔥 依次尝试每个搜索拼音
    for search_pinyin, search_type in search_pinyins:
        matches = []
        search_pinyin_lower = search_pinyin.lower()

        for epw_file in epw_files:
            filename = os.path.basename(epw_file)

            # 解析文件名：CHN_省份.城市.站号_CSWD.epw
            match = re.match(r'CHN_([^.]+)\.([^.]+)\.([^_]+)_CSWD\.epw', filename)
            if not match:
                continue

            province_en = match.group(1).lower()
            city_en = match.group(2).lower()

            # 匹配逻辑：市级优先，省级次之
            score = 0
            # 🔥 核心逻辑改进：根据当前搜索的类型，严格限定匹配字段
            if search_type == '市级':
                if city_en == search_pinyin_lower:
                    score = 100
                elif search_pinyin_lower in city_en:
                    score = 80
            elif search_type == '省级':
                # 如果是找省，只看文件名第一段（province_en），不看城市段
                if province_en == search_pinyin_lower:
                    # 只有当城市段是通用标识（如 'default'）或与省名相同时，才认为是全省通用文件
                    # 如果城市段是 'nanjing'，即便它是江苏的，也说明它是个市级专项文件，不给分
                    if city_en in ['default', 'base', 'standard', province_en]:
                        score = 100
                    else:
                        # 发现它是某城市的专项文件，如果是搜省，我们宁可不给分
                        score = 0

            # if city_en == search_pinyin_lower:
            #     score = 100  # 市名精确匹配
            # elif province_en == search_pinyin_lower:
            #     score = 90  # 省名精确匹配
            # elif search_pinyin_lower in city_en:
            #     score = 80  # 市名包含
            # elif search_pinyin_lower in province_en:
            #     score = 70  # 省名包含

            if score > 0:
                matches.append({
                    'file': epw_file,
                    'filename': filename,
                    'score': score
                })

        # 按评分排序
        matches.sort(key=lambda x: x['score'], reverse=True)

        if matches:
            best_match = matches[0]
            print(f"✓ 找到匹配的文件: {best_match['filename']} (匹配度: {best_match['score']}, {search_type})")
            return best_match['file']
        else:
            print(f"⏭️  未找到 {search_pinyin}({search_type}) 的CSWD文件，继续尝试...")

    # 所有拼音都未找到匹配
    print(f"⚠️ 所有搜索策略均未找到区域'{region}'的匹配CSWD文件")
    print(f"   可用的CSWD文件（前10个）:")
    for epw_file in epw_files[:10]:
        print(f"   - {os.path.basename(epw_file)}")
    if len(epw_files) > 10:
        print(f"   ... 还有 {len(epw_files) - 10} 个文件")

    return None


def read_epw_hourly_data(epw_path: str) -> pd.DataFrame:
    """
    读取CSWD文件的逐小时气象数据
    
    参数：
        epw_path: CSWD文件完整路径
    
    返回：
        DataFrame，包含以下列：
        - datetime: 时间戳
        - year, month, day, hour: 时间分量
        - GHI: 全局水平逐小时辐射量，单位：kWh/m²
        - DHI: 散射水平逐小时辐射量，单位：kWh/m²
        - hourly_ambient_temperature: 逐小时环境气温（CSWD干球温度），单位：°C
        - hourly_wind_speed: 逐小时风速，单位：m/s
    """
    # 尝试不同编码读取
    try:
        df = pd.read_csv(epw_path, skiprows=8, header=None, encoding='utf-8')
    except UnicodeDecodeError:
        df = pd.read_csv(epw_path, skiprows=8, header=None, encoding='gbk')
    
    # 提取时间信息
    data = pd.DataFrame()
    data['year'] = df[0].astype(int)
    data['month'] = df[1].astype(int)
    data['day'] = df[2].astype(int)
    data['hour'] = df[3].astype(int) - 1  # CSWD中1表示0:00-1:00
    
    # 创建datetime列
    data['datetime'] = pd.to_datetime(data[['year', 'month', 'day']]) + \
                       pd.to_timedelta(data['hour'], unit='h')
    
    # 提取辐射数据并转换单位（Wh/m² -> kWh/m²），保留原有辐射处理逻辑
    data['GHI'] = df[13] / 1000.0  # 全局水平辐射
    data['DHI'] = df[15] / 1000.0  # 散射水平辐射

    # 新增：提取CSWD原始逐小时干球气温和风速，保留原单位
    # 标准CSWD格式中，第7列（索引6）为干球温度，第22列（索引21）为风速。
    data['hourly_ambient_temperature'] = pd.to_numeric(df[6], errors='coerce')
    data['hourly_wind_speed'] = pd.to_numeric(df[21], errors='coerce')

    # 原有辐射缺失值处理不变
    data['GHI'] = data['GHI'].fillna(0)
    data['DHI'] = data['DHI'].fillna(0)

    # 标准CSWD的气温/风速缺测标记分别为99.9°C / 999 m/s。
    # 不以零替代这些缺失值，否则会使逐时温度模型产生不可靠结果。
    invalid_temperature = (
        data['hourly_ambient_temperature'].isna()
        | (data['hourly_ambient_temperature'] == 99.9)
    )
    invalid_wind = (
        data['hourly_wind_speed'].isna()
        | (data['hourly_wind_speed'] == 999)
        | (data['hourly_wind_speed'] < 0)
    )
    if invalid_temperature.any() or invalid_wind.any():
        raise ValueError(
            "CSWD逐小时气温或风速存在缺失/无效值："
            f"气温 {int(invalid_temperature.sum())} 条，"
            f"风速 {int(invalid_wind.sum())} 条。请检查CSWD源文件。"
        )

    return data


def read_epw_location(epw_path: str) -> Dict[str, float]:
    """
    从CSWD文件头部读取地理位置信息
    
    参数：
        epw_path: CSWD文件完整路径
    
    返回：
        字典，包含：
        - latitude: 纬度（度）
        - longitude: 经度（度）
        - city: 城市名称
        - country: 国家代码
    """
    # 尝试不同编码读取
    try:
        with open(epw_path, 'r', encoding='utf-8') as f:
            lines = f.readlines()
    except UnicodeDecodeError:
        with open(epw_path, 'r', encoding='gbk') as f:
            lines = f.readlines()
    
    # 第一行是LOCATION信息
    location_line = lines[0].strip().split(',')
    
    return {
        'city': location_line[1].strip(),
        'country': location_line[3].strip(),
        'source': location_line[4].strip(),  # 新增：数据来源，如 CSWD
        'wmo': location_line[5].strip(),  # 新增：WMO站号，如 583620
        'latitude': float(location_line[6]),
        'longitude': float(location_line[7])
    }


def load_epw_data(region: str, epw_folder: str = DEFAULT_CSWD_FOLDER) -> Tuple[Optional[pd.DataFrame], Optional[Dict]]:
    """
    一站式加载CSWD数据（查找+读取+解析）
    
    参数：
        region: 区域名称，如"北京"、"江苏省"
        epw_folder: 文件夹路径
    
    返回：
        (hourly_data, location_info) 元组
        - hourly_data: 逐小时数据DataFrame，失败返回None
        - location_info: 地理位置信息字典，失败返回None
    """
    # 1. 查找CSWD文件
    epw_path = find_epw_file(region, epw_folder)
    if not epw_path:
        return None, None
    
    try:
        # 2. 读取逐小时数据
        hourly_data = read_epw_hourly_data(epw_path)
        
        # 3. 读取位置信息
        location_info = read_epw_location(epw_path)

        # 站点信息输出
        print(f"📍 CSWD站点信息（单点数据）")
        print(f"   文件  : {os.path.basename(epw_path)}")
        print(f"   城市  : {location_info['city']}")
        print(f"   来源  : {location_info['source']}")
        print(f"   WMO站号: {location_info['wmo']}")
        print(f"   纬度  : {location_info['latitude']:.4f}°N")
        print(f"   经度  : {location_info['longitude']:.4f}°E")
        print(f"   ⚠️  注意：CSWD为单站点数据，仅代表该气象站所在位置")
        print(f"   数据量: {len(hourly_data)} 小时（{'完整年' if len(hourly_data) == 8760 else '非完整年，请核查'}）")
        # print(f"✓ CSWD数据加载成功")
        # print(f"  地点: {location_info['city']}")
        # print(f"  纬度: {location_info['latitude']:.2f}°")
        # print(f"  经度: {location_info['longitude']:.2f}°")
        # print(f"  数据记录数: {len(hourly_data)} 小时")
        
        return hourly_data, location_info
        
    except Exception as e:
        print(f"❌ CSWD数据读取失败: {e}")
        return None, None
