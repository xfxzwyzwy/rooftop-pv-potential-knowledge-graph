"""
地名消歧工具
基于 RegionMapper 实现地名重名检测和用户交互
"""

from typing import List, Dict, Optional, Tuple
from .region_mapper import RegionMapper
import re


class RegionDisambiguator:
    """地名消歧器"""

    def __init__(self, region_mapper: RegionMapper):
        self.mapper = region_mapper

    def parse_region_hierarchy(self, text: str) -> Dict[str, str]:
        """
        解析地名层级关系 - 增强版
        """
        result = {'raw': text}

        # 匹配模式: (省/市)-(市/区/县)
        patterns = [
            r'(.+?(?:省|自治区))(.+?(?:市|区|县|旗))',  # 省-市/区
            r'(.+?市)(.+?(?:区|县))',  # 市-区/县
        ]

        for pattern in patterns:
            match = re.match(pattern, text)
            if match:
                result['parent'] = match.group(1)
                result['target'] = match.group(2)
                return result

        # 🔥 新增: 尝试分词查找
        for i in range(1, len(text)):
            part1 = text[:i]
            part2 = text[i:]

            # 检查两部分是否都是有效地名
            info1 = self.mapper.find(part1)
            info2 = self.mapper.find(part2)

            if info1 and info2:
                # 判断层级关系
                if self._is_parent_of(info1, info2):
                    result['parent'] = info1['standard_name']
                    result['target'] = info2['standard_name']
                    print(f"✓ 智能拆分: {text} → parent={result['parent']}, target={result['target']}")
                    return result

        # 无法解析层级,全部视为目标
        result['target'] = text
        return result

    def _is_parent_of(self, parent_info: Dict, child_info: Dict) -> bool:
        """判断 parent 是否是 child 的上级行政区"""
        parent_name = parent_info['standard_name']

        # 检查 child 的省或市是否匹配 parent
        if child_info.get('province') == parent_name:
            return True
        if child_info.get('city') == parent_name:
            return True

        return False

    def find_all_candidates(self, region_name: str, parent: str = None) -> List[Dict]:
        """查找所有可能的候选地区"""
        candidates = []

        region_lower = region_name.strip().lower()
        region_short = self.mapper._normalize_name(region_name).lower()

        seen_names = set()

        # 县级索引
        for key, info in self.mapper.county_index.items():
            if (key == region_lower or
                    key == region_short or
                    self.mapper._normalize_name(info['standard_name']).lower() == region_short):

                full_path = self._build_full_path(info)

                # 如果有parent限定，检查是否匹配
                if parent and not self._match_parent(info, parent):
                    continue

                if full_path not in seen_names:
                    candidates.append(self._format_candidate(info))
                    seen_names.add(full_path)

        # 市级索引
        for key, info in self.mapper.city_index.items():
            if (key == region_lower or
                    key == region_short or
                    self.mapper._normalize_name(info['standard_name']).lower() == region_short):

                full_path = self._build_full_path(info)

                if parent and not self._match_parent(info, parent):
                    continue

                if full_path not in seen_names:
                    candidates.append(self._format_candidate(info))
                    seen_names.add(full_path)
        # 🔥 新增：省级索引
        for key, info in self.mapper.province_index.items():
            if (key == region_lower or
                    key == region_short or
                    self.mapper._normalize_name(info['standard_name']).lower() == region_short):

                full_path = self._build_full_path(info)

                # 省级一般没有parent限定，但如果有的话也检查
                if parent and not self._match_parent(info, parent):
                    continue

                if full_path not in seen_names:
                    candidates.append(self._format_candidate(info))
                    seen_names.add(full_path)

        return candidates

    def _match_parent(self, region_info: Dict, parent: str) -> bool:
        """检查地区是否属于指定的上级行政区"""
        parent_lower = parent.strip().lower()
        parent_short = self.mapper._normalize_name(parent).lower()

        # 🔥 新增：同时检查完整名称和简称
        parent_variants = {parent_lower, parent_short}

        # 检查省
        if region_info.get('province'):
            province = region_info['province']
            province_variants = {
                province.lower(),
                self.mapper._normalize_name(province).lower()
            }
            if parent_variants & province_variants:  # 集合交集
                return True

        # 检查市
        if region_info.get('city'):
            city = region_info['city']
            city_variants = {
                city.lower(),
                self.mapper._normalize_name(city).lower()
            }
            if parent_variants & city_variants:
                return True

        return False

    def _build_full_path(self, info: Dict) -> str:
        """构建完整路径"""
        parts = []
        if info.get('province'):
            parts.append(info['province'])
        if info.get('city') and info['city'] != info.get('province'):
            parts.append(info['city'])
        # if info.get('standard_name'):
        if info.get('standard_name') and info['standard_name'] != info.get('province'):
            parts.append(info['standard_name'])
        return '-'.join(parts)

    def _format_candidate(self, info: Dict) -> Dict:
        """格式化候选项 - ✅ 修复county字段"""
        result = {
            **info,
            'full_path': self._build_full_path(info),
            'display_name': self._build_display_name(info)
        }
        
        # 🔥 关键修复：确保county字段被正确设置
        if info['level'] == 'county':
            result['county'] = info['standard_name']
        elif info['level'] == 'city':
            result['county'] = None
            result['city'] = info['standard_name']  # ← 补上这行
        elif info['level'] == 'province':
            result['county'] = None
            result['city'] = None  # 🔥 省级也没有市
            result['province'] = info['standard_name']  # ← 补上这行（顺带修province）
            
        return result

    def _build_display_name(self, info: Dict) -> str:
        """构建用于显示的名称"""
        if info['level'] == 'county':
            if info.get('is_direct_city'):
                return f"{info['province']}-{info['standard_name']}"
            else:
                return f"{info['province']}-{info['city']}-{info['standard_name']}"
        elif info['level'] == 'city':
            return f"{info['province']}-{info['standard_name']}"
        else:
            return info['standard_name']

    def disambiguate(self, region_text: str) -> Optional[Dict]:
        """
        执行地名消歧(包含用户交互)

        参数:
            region_text: 用户输入的地区文本(如"朝阳区"、"北京市朝阳区")

        返回:
            确定的地区信息字典,或None(如果用户取消)
        """
        # 1. 解析层级关系
        hierarchy = self.parse_region_hierarchy(region_text)
        target = hierarchy['target']
        parent = hierarchy.get('parent')

        print(f"\n🔍 解析地名: {region_text}")
        # print(f"   目标地区: {target}")
        if parent:
            print(f"   上级限定: {parent}")

        # 2. 查找所有候选
        candidates = self.find_all_candidates(target, parent)

        if not candidates:
            print(f"❌ 未找到地区: {target}")
            suggestions = self.mapper.suggest_alternatives(target)
            if suggestions:
                print(f"💡 您是否想查询: {', '.join(suggestions[:3])}")
            return None

        # 3. 如果只有一个候选,直接返回
        if len(candidates) == 1:
            # print(f"✅ 确定地区: {candidates[0]['display_name']}")
            return candidates[0]

        # 4. 多个候选,需要用户确认
        print(f"\n⚠️  检测到 {len(candidates)} 个同名地区,请选择:")
        for i, candidate in enumerate(candidates, 1):
            print(f"   {i}. {candidate['display_name']}")

        while True:
            try:
                choice = input("\n请输入数字(1-{}),或输入0取消: ".format(len(candidates)))
                choice_num = int(choice)

                if choice_num == 0:
                    print("❌ 用户取消")
                    return None

                if 1 <= choice_num <= len(candidates):
                    selected = candidates[choice_num - 1]
                    # print(f"✅ 您选择了: {selected['display_name']}")
                    return selected
                else:
                    print("⚠️  输入无效,请重新输入")
            except ValueError:
                print("⚠️  请输入数字")
