"""
地名标准化查找系统
基于Excel映射表，提供统一的地区查找接口
Generated at: 2026-01-13
"""

import pandas as pd
import re
from typing import Optional, Dict, List
from pathlib import Path


class RegionMapper:
    """
    地名标准化查找器
    
    功能：
    1. 加载Excel行政区划数据，建立多重索引
    2. 支持中文、拼音、简称查找
    3. 自动识别行政级别（省/市/县）
    4. 返回标准化的地区信息
    """
    
    def __init__(self, excel_path: str):
        """
        初始化地名映射器
        
        参数：
            excel_path: 行政区划Excel文件路径
        """
        self.excel_path = excel_path
        self.df = None
        self.county_index = {}  # 县级索引
        self.city_index = {}    # 市级索引
        self.province_index = {} # 省级索引
        
        self._load_data()
        self._build_index()
    
    def _load_data(self):
        """加载Excel数据"""
        try:
            self.df = pd.read_excel(self.excel_path)
            # 清理空行
            self.df = self.df.dropna(subset=['县级', '地级', '省级'], how='all')
            # print(f"✓ 加载行政区划数据: {len(self.df)} 条记录")
        except Exception as e:
            raise RuntimeError(f"❌ 无法加载Excel文件: {e}")
    
    def _normalize_name(self, name: str) -> str:
        """
        标准化地名：去除常见后缀
        
        示例：
            北京市 → 北京
            海淀区 → 海淀
            江苏省 → 江苏
        """
        if not name or pd.isna(name):
            return ""
        
        name = str(name).strip()
        
        # 去除常见后缀
        suffixes = ['省', '市', '自治区', '特别行政区', '地区', '州', '盟', '县', '区', '旗']
        for suffix in suffixes:
            if name.endswith(suffix):
                return name[:-len(suffix)]
        
        return name
    
    def _build_index(self):
        """
        建立多重索引
        
        索引策略：
        1. 精确匹配：完整名称（如"北京市"）
        2. 简称匹配：去后缀（如"北京"）
        3. 拼音匹配：英文名（如"beijing"）
        """
        # print("🔨 构建地名索引...")
        
        for idx, row in self.df.iterrows():
            county = row['县级']
            city = row['地级']
            province = row['省级']

            # 🔥 新增: 获取FID (第一列)
            fid = row.iloc[0]  # Excel第一列就是FID

            pinyin_county = row['ENG_NAME_3'] if pd.notna(row['ENG_NAME_3']) else None
            pinyin_city = row['ENG_NAME_2'] if pd.notna(row['ENG_NAME_2']) else None
            pinyin_province = row['ENG_NAME_1'] if pd.notna(row['ENG_NAME_1']) else None
            
            # 跳过无效数据
            if pd.isna(county) or pd.isna(province):
                continue
            
            # ========== 县级索引 ==========
            if pd.notna(county):
                # 🔥 关键修复: 判断是否直辖市
                is_direct_city = (city == province) if pd.notna(city) and city != "不统计" else False
                county_info = {
                    'fid': fid,  # 🔥 新增这一行
                    'standard_name': county,
                    'city': city if pd.notna(city) and city != "不统计" else None,
                    'province': province,
                    'pinyin_county': pinyin_county.lower() if pinyin_county else None,
                    'pinyin_city': pinyin_city.lower() if pinyin_city else None,
                    'pinyin_province': pinyin_province.lower() if pinyin_province else None,
                    'level': 'county',
                    'is_direct_city': is_direct_city
                }
                
                # 完整名称索引（如"海淀区"）
                self.county_index[county.lower()] = county_info
                
                # 简称索引（如"海淀"）
                county_short = self._normalize_name(county).lower()
                if county_short and county_short not in self.county_index:
                    self.county_index[county_short] = county_info
                
                # 拼音索引（如"haidian"）
                if pinyin_county:
                    pinyin_key = pinyin_county.lower()
                    if pinyin_key not in self.county_index:
                        self.county_index[pinyin_key] = county_info
            
            # ========== 市级索引 ==========
            if pd.notna(city) and city != "不统计":
                # 检查是否已存在（避免重复）
                if city.lower() not in self.city_index:
                    city_info = {
                        'fid': fid,  # 🔥 新增这一行
                        'standard_name': city,
                        'province': province,
                        'pinyin_city': pinyin_city.lower() if pinyin_city else None,
                        'pinyin_province': pinyin_province.lower() if pinyin_province else None,
                        'level': 'city',
                        'is_direct_city': (city == province)  # 直辖市判断
                    }
                    
                    # 完整名称索引
                    self.city_index[city.lower()] = city_info
                    
                    # 简称索引
                    city_short = self._normalize_name(city).lower()
                    if city_short and city_short not in self.city_index:
                        self.city_index[city_short] = city_info
                    
                    # 拼音索引
                    if pinyin_city:
                        pinyin_key = pinyin_city.lower()
                        if pinyin_key not in self.city_index:
                            self.city_index[pinyin_key] = city_info
            
            # ========== 省级索引 ==========
            if pd.notna(province):
                if province.lower() not in self.province_index:
                    province_info = {
                        'fid': fid,  # 🔥 新增这一行
                        'standard_name': province,
                        'province': province,
                        'pinyin_province': pinyin_province.lower() if pinyin_province else None,
                        'level': 'province'
                    }
                    
                    # 完整名称索引
                    self.province_index[province.lower()] = province_info
                    
                    # 简称索引
                    province_short = self._normalize_name(province).lower()
                    if province_short and province_short not in self.province_index:
                        self.province_index[province_short] = province_info
                    
                    # 拼音索引
                    if pinyin_province:
                        pinyin_key = pinyin_province.lower()
                        if pinyin_key not in self.province_index:
                            self.province_index[pinyin_key] = province_info
        
        # print(f"✓ 索引构建完成")
        # print(f"  - 县级: {len(self.county_index)} 条")
        # print(f"  - 市级: {len(self.city_index)} 条")
        # print(f"  - 省级: {len(self.province_index)} 条")

    def find_by_fid(self, fid: int) -> Optional[Dict]:
        """通过FID查找地区"""
        for info in list(self.county_index.values()) + list(self.city_index.values()) + list(
                self.province_index.values()):
            if info.get('fid') == fid:
                result = info.copy()
                result['input'] = f"FID:{fid}"
                if result['level'] == 'county':
                    result['county'] = result['standard_name']
                    if not result.get('city'):
                        result['city'] = result['province']
                elif result['level'] == 'city':
                    result['city'] = result['standard_name']
                    result['county'] = None
                return result
        return None

    def find(self, region: str) -> Optional[Dict]:
        """
        智能查找地区信息

        查找优先级：
        1. 县级 → 2. 市级 → 3. 省级

        参数：
            region: 地区名称（支持中文、拼音、简称）
                   如："北京"、"beijing"、"海淀区"、"haidian"

        返回：
            地区信息字典，格式：
            {
                'input': '原始输入',
                'standard_name': '标准全称',
                'level': 'county/city/province',
                'province': '所属省（标准名）',
                'city': '所属市（标准名，可能为None）',
                'county': '县名（仅县级有值）',
                'pinyin_province': '省拼音',
                'pinyin_city': '市拼音',
                'pinyin_county': '县拼音',
                'is_direct_city': True/False  # 是否直辖市
            }

            如果未找到，返回None
        """
        if not region:
            return None

        # 标准化输入
        region_lower = region.strip().lower()

        # 1. 查找县级
        if region_lower in self.county_index:
            info = self.county_index[region_lower].copy()
            info['input'] = region
            info['county'] = info['standard_name']  # ✅ 关键修复：设置county字段

            # 处理省直管县情况（city为None）
            if not info['city']:
                info['city'] = info['province']  # 省直管县，市级置为省

            # 判断是否直辖市
            info['is_direct_city'] = (info['city'] == info['province'])

            return info

        # 2. 查找市级
        if region_lower in self.city_index:
            info = self.city_index[region_lower].copy()
            info['input'] = region
            info['city'] = info['standard_name']
            info['county'] = None
            info['pinyin_county'] = None
            return info

        # 3. 查找省级
        if region_lower in self.province_index:
            info = self.province_index[region_lower].copy()
            info['input'] = region
            info['province'] = info['standard_name']
            info['city'] = None
            info['county'] = None
            info['pinyin_city'] = None
            info['pinyin_county'] = None
            info['is_direct_city'] = False
            return info

        # 未找到
        return None

    def get_building_table_name(self, region_info: Dict) -> str:
        """
        根据地区信息生成建筑表名

        规则：
        - 直辖市(北京/上海/天津/重庆): building_beijing
        - 地级市: 使用所属省的拼音 building_jiangsu (苏州→江苏)
        - 县级: 使用所属省的拼音 building_jilin (朝阳区长春→吉林)

        核心原则: building 表按省/直辖市存储,所以:
          - 直辖市用自己的拼音
          - 其他都用省的拼音

        参数:
            region_info: find()返回的地区信息字典

        返回:
            建筑表名，如"building_beijing"
        """
        if region_info['level'] == 'province':
            # 省级不支持(因为太大了)
            raise ValueError(f"暂不支持省级查询: {region_info['standard_name']}")

        # 🔥 关键修改: 根据是否直辖市决定用哪个拼音
        if region_info.get('is_direct_city'):
            # 直辖市: 用市拼音
            # 例如: 北京市朝阳区 → is_direct_city=True → pinyin_city='beijing'
            pinyin = region_info.get('pinyin_city')
            print(f"   🏙️  直辖市区域,使用市拼音: {pinyin}")
        else:
            # 非直辖市: 用省拼音
            # 例如: 长春市朝阳区 → is_direct_city=False → pinyin_province='jilin'
            # 例如: 苏州市 → is_direct_city=False → pinyin_province='jiangsu'
            pinyin = region_info.get('pinyin_province')
            print(f"   🗺️  非直辖市区域,使用省拼音: {pinyin}")

        if not pinyin:
            raise ValueError(f"无法获取建筑表名：拼音缺失 (region_info: {region_info})")

        return f"building_{pinyin}"
    
    def suggest_alternatives(self, query: str, max_suggestions: int = 5) -> List[str]:
        """
        当查找失败时，提供可能的候选项
        
        参数：
            query: 用户输入
            max_suggestions: 最多返回的建议数量
        
        返回：
            建议列表
        """
        query_lower = query.lower()
        suggestions = []
        
        # 模糊匹配：查找包含关键字的地区
        for key in self.county_index.keys():
            if query_lower in key or key in query_lower:
                suggestions.append(self.county_index[key]['standard_name'])
        
        for key in self.city_index.keys():
            if query_lower in key or key in query_lower:
                name = self.city_index[key]['standard_name']
                if name not in suggestions:
                    suggestions.append(name)
        
        for key in self.province_index.keys():
            if query_lower in key or key in query_lower:
                name = self.province_index[key]['standard_name']
                if name not in suggestions:
                    suggestions.append(name)
        
        return suggestions[:max_suggestions]


# ========== 全局单例 ==========
_global_mapper: Optional[RegionMapper] = None


def get_region_mapper(excel_path: str = None) -> RegionMapper:
    """
    获取全局RegionMapper实例（单例模式）
    
    参数：
        excel_path: Excel文件路径（仅第一次调用时需要）
    
    返回：
        RegionMapper实例
    """
    global _global_mapper
    
    if _global_mapper is None:
        if excel_path is None:
            raise ValueError("首次调用需要提供excel_path参数")
        _global_mapper = RegionMapper(excel_path)
    
    return _global_mapper


# ========== 便捷函数 ==========
def find_region(region: str, excel_path: str = None) -> Optional[Dict]:
    """
    便捷函数：快速查找地区
    
    参数：
        region: 地区名称
        excel_path: Excel路径（可选，首次调用时必需）
    
    返回：
        地区信息字典
    """
    mapper = get_region_mapper(excel_path)
    return mapper.find(region)


if __name__ == "__main__":
    # 测试代码
    excel_path = "/mnt/user-data/uploads/行政区划.xlsx"
    
    mapper = RegionMapper(excel_path)
    
    # 测试案例
    test_cases = [
        "北京",
        "beijing",
        "Beijing",
        "海淀区",
        "haidian",
        "苏州",
        "suzhou",
        "江苏",
        "jiangsu",
        "重庆",
        "chongqing"
    ]
    
    print("\n" + "=" * 60)
    print("测试地名查找")
    print("=" * 60)
    
    for test in test_cases:
        result = mapper.find(test)
        if result:
            print(f"\n输入: {test}")
            print(f"  标准名: {result['standard_name']}")
            print(f"  级别: {result['level']}")
            print(f"  省: {result['province']}")
            print(f"  市: {result.get('city', 'N/A')}")
            if result['level'] == 'county':
                print(f"  县: {result.get('county', 'N/A')}")
            print(f"  直辖市: {result.get('is_direct_city', False)}")
            
            # 测试建筑表名
            try:
                table_name = mapper.get_building_table_name(result)
                print(f"  建筑表: {table_name}")
            except ValueError as e:
                print(f"  建筑表: {e}")
        else:
            print(f"\n输入: {test}")
            print(f"  ❌ 未找到")
            suggestions = mapper.suggest_alternatives(test)
            if suggestions:
                print(f"  建议: {', '.join(suggestions[:3])}")
