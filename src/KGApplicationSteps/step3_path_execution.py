# Pipeline/src/ApplicationSteps/step3_path_execution.py
import sys
import json
# from src.utils.deepseek_client import DeepSeekClient
import json
import importlib.util
import os
from collections import deque, defaultdict
from typing import Dict, List, Any, Optional

# 🔥 新增：从Excel读取功能区类型映射表
import pandas as pd


def load_functional_zone_mapping(excel_path: str = None) -> Dict[str, Any]:
    """
    从Excel文件加载功能区类型映射表
    Excel结构: Level-I, Level-II, Class value, Definition
    """
    # 默认路径：与当前文件同目录
    if excel_path is None:
        current_dir = os.path.dirname(os.path.abspath(__file__))
        excel_path = os.path.join(current_dir, 'EULUC-China_2_0.xlsx')

    mapping = {}

    # 中文关键词到英文Level的映射（用于匹配用户输入）
    chinese_to_english = {
        # 居住类 -> 0
        '居住': ['residential', '101 residential'],
        '住宅': ['residential', '101 residential'],
        # 商业办公类 -> 1
        '商业办公': ['business office', '201 business office'],
        '办公': ['business office', '201 business office'],
        '办公楼': ['business office', '201 business office'],
        '写字楼': ['business office', '201 business office'],
        # 商业服务类 -> 2
        '商业建筑': ['commercial service', '202 commercial service'],
        '商业服务': ['commercial service', '202 commercial service'],
        '零售': ['commercial service', '202 commercial service'],
        '餐饮': ['commercial service', '202 commercial service'],
        # 工业类 -> 3
        '工业': ['industrial', '301 industrial'],
        '工业区': ['industrial', '301 industrial'],
        '工业用地': ['industrial', '301 industrial'],
        '厂房': ['industrial', '301 industrial'],
        '仓库': ['industrial', '301 industrial'],
        '制造': ['industrial', '301 industrial'],
        # 交通站点类 -> 4
        '交通': ['transportation stations', '402 transportation stations'],
        '车站': ['transportation stations', '402 transportation stations'],
        '火车站': ['transportation stations', '402 transportation stations'],
        '汽车站': ['transportation stations', '402 transportation stations'],
        # 机场类 -> 5
        '机场': ['airport facilities', '403 airport facilities'],
        # 行政类 -> 6
        '行政': ['administrative', '501 administrative'],
        '政府': ['administrative', '501 administrative'],
        '机关': ['administrative', '501 administrative'],
        # 教育类 -> 7
        '教育': ['educational', '502 educational'],
        '学校': ['educational', '502 educational'],
        '大学': ['educational', '502 educational'],
        '科研': ['educational', '502 educational'],
        # 医疗类 -> 8
        '医疗': ['medical', '503 medical'],
        '医院': ['medical', '503 medical'],
        '卫生': ['medical', '503 medical'],
        # 体育文化类 -> 9
        '体育': ['sport and cultural', '504 sport and cultural'],
        '文化': ['sport and cultural', '504 sport and cultural'],
        '图书馆': ['sport and cultural', '504 sport and cultural'],
        '博物馆': ['sport and cultural', '504 sport and cultural'],
        # 公园绿地类 -> 10
        '公园': ['park and greenspace', '505 park and greenspace'],
        '绿地': ['park and greenspace', '505 park and greenspace'],
        # 组合类
        # 组合类：商业办公 + 商业服务 + 工业
        '工商业': None,
        '工商': None,
        '工业和商业': None,
        '工业及商业': None,
        '工业与商业': None,
        '商业及工业': None,
        '工商业用地': None,
    }


    df = pd.read_excel(excel_path)

    # 构建英文关键词到Class value的映射
    english_to_value = {}
    for _, row in df.iterrows():
        class_value = row['Class value']
        if class_value == '/' or pd.isna(class_value):
            continue
        class_value = int(class_value)

        # Level-I 映射
        level1 = str(row['Level-I']).lower() if pd.notna(row['Level-I']) else ''
        if level1:
            english_to_value[level1] = class_value
            # 去掉编号的版本
            level1_clean = ' '.join(level1.split()[1:]) if ' ' in level1 else level1
            english_to_value[level1_clean] = class_value

        # Level-II 映射
        level2 = str(row['Level-II']).lower() if pd.notna(row['Level-II']) else ''
        if level2:
            english_to_value[level2] = class_value
            level2_clean = ' '.join(level2.split()[1:]) if ' ' in level2 else level2
            english_to_value[level2_clean] = class_value

    # 构建最终的中文映射表
    for chinese_key, english_keys in chinese_to_english.items():
        if english_keys is None:
            # 特殊组合类
            if chinese_key in [
                '工商业', '工商',
                '工商业建筑', '工商建筑',
                '工业和商业建筑', '工业及商业建筑',
                '工业与商业建筑', '商业及工业建筑',
                '工商业用地'
            ]:
                mapping[chinese_key] = [1, 2, 3]
        else:
            for eng_key in english_keys:
                if eng_key in english_to_value:
                    mapping[chinese_key] = english_to_value[eng_key]
                    break

    # print(f"✅ 从 {excel_path} 加载功能区映射表成功，共 {len(mapping)} 个映射")

    return mapping
# 全局加载映射表（模块导入时执行一次）
FUNCTIONAL_ZONE_MAPPING = load_functional_zone_mapping()

# 🔥 新增：参数名到条件关键词的映射规则
PARAM_NAME_TO_KEYWORD_MAPPING = {
    'region': ['区', '市', '县', '镇', '街道'],
    'functional_zone_type': list(FUNCTIONAL_ZONE_MAPPING.keys()),  # 动态获取所有功能区关键词
    'building_type': ['建筑', '屋顶', '光伏'],
}

# 🔥 新增：参数绑定组
# 规则：当路径中同时出现 trigger_params（用户必须输入的叶子参数），
#       则强制要求用户也输入 forced_params，禁止使用知识图谱中的默认值。
# 原因：用户提供的物理尺寸（长/宽）必须与同一来源的电气参数（功率/效率）配套，
#       不能混用知识图谱中的默认效率/功率。
PARAM_BINDING_GROUPS = [
    {
        'trigger_params': {'pv_module_length', 'pv_module_width'},
        'forced_params':  {'pv_module_rated_power', 'pv_module_conversion_efficiency'},
    }
]
class PathExecutionStep:
    """Step4: 路径执行 - 执行生成的函数路径并计算结果"""
    
    def get_step_name(self):
        return "Path execution"

    # ===== 1113修改：全部路径统一收集用户输入 =====
    def collect_all_paths_user_inputs(self, context, all_paths):
        """
        在执行任何路径之前，统一收集全部候选路径需要的用户输入。
        保留原有参数识别、默认值、条件关键词、绑定约束和跳过机制。
        """
        computer_path_file = context.get('computer_path_file')
        if not computer_path_file:
            raise Exception("未找到计算机路径文件，请先执行路径生成步骤")

        # 使用同一个引擎扫描全部路径，汇总参数及其ID映射
        engine = ExecutionEngine(computer_path_file, context)

        print("\n" + "=" * 50)
        print("开始统一收集全部候选路径的用户输入参数")
        print("=" * 50)

        # -------------------------------------------------
        # 第一轮：扫描全部路径，收集基础用户输入参数
        # -------------------------------------------------
        all_pending = {}
        skipped_paths = set()

        for path_item in all_paths:
            path_id = (
                path_item.get('path_id')
                if isinstance(path_item, dict)
                else path_item
            )

            try:
                pending_inputs = engine.collect_user_inputs(path_id)

                for param in pending_inputs:
                    param_name = param['name']

                    # 按参数名称去重
                    if param_name not in all_pending:
                        all_pending[param_name] = param

            except ValueError as e:
                if "__PATH_SKIPPED__" in str(e):
                    skipped_paths.add(path_id)
                    continue
                raise

        # -------------------------------------------------
        # 统一询问第一轮收集到的参数
        # -------------------------------------------------
        def ask_user(param):
            prompt = f"  Please enter '{param['name']}'"

            if param.get('description'):
                prompt += f" ({param['description']})"

            if param.get('unit'):
                prompt += f" [Unit: {param['unit']}]"

            prompt += " (Press Enter to skip): "

            value = input(prompt)

            # replacement_costs 是可选字典，回车表示空字典
            if param['name'] == 'replacement_costs' and not value.strip():
                engine.set_user_input(
                    param['id'], param['name'], {}
                )
                print("  replacement_costs 使用空字典 {}")
                return

            # 其他必需参数：回车表示不可用
            if not value.strip():
                print(
                    f"  跳过参数 [{param['name']}]，"
                    "所有依赖该参数的路径将被跳过。"
                )
                engine.parameter_registry.mark_unavailable(
                    param['name']
                )
                return

            engine.set_user_input(
                param['id'], param['name'], value
            )

        print(f"\n第一轮共发现 {len(all_pending)} 个待输入参数。")

        for param in all_pending.values():
            ask_user(param)

        # -------------------------------------------------
        # 第二轮：重新扫描全部路径，触发组件参数绑定约束
        # -------------------------------------------------
        extra_pending = {}

        for path_item in all_paths:
            path_id = (
                path_item.get('path_id')
                if isinstance(path_item, dict)
                else path_item
            )

            try:
                pending_inputs = engine.collect_user_inputs(path_id)

                for param in pending_inputs:
                    param_name = param['name']

                    if param_name not in all_pending:
                        extra_pending[param_name] = param

            except ValueError as e:
                if "__PATH_SKIPPED__" in str(e):
                    skipped_paths.add(path_id)
                    continue
                raise

        print(f"\n第二轮新增 {len(extra_pending)} 个绑定约束参数。")

        for param in extra_pending.values():
            ask_user(param)

        # -------------------------------------------------
        # 第三轮：检查是否仍有未收集参数
        # -------------------------------------------------
        unresolved = {}

        for path_item in all_paths:
            path_id = (
                path_item.get('path_id')
                if isinstance(path_item, dict)
                else path_item
            )

            try:
                pending_inputs = engine.collect_user_inputs(path_id)

                for param in pending_inputs:
                    unresolved[param['name']] = param

            except ValueError as e:
                if "__PATH_SKIPPED__" in str(e):
                    skipped_paths.add(path_id)
                    continue
                raise

        if unresolved:
            names = ", ".join(unresolved.keys())
            raise ValueError(
                f"统一参数收集后仍存在未解决的参数：{names}"
            )

        context['unified_input_collection_completed'] = True

        print("\n" + "=" * 50)
        print("全部路径的用户输入参数收集完成")
        print(f"已标记跳过的路径：{sorted(skipped_paths)}")
        print("=" * 50)

    # ===== 1113修改结束 =====

    # ===== 1113修改：路径执行阶段不再询问用户 =====
    def execute(self, context):
        computer_path_file = context.get('computer_path_file')

        if not computer_path_file:
            raise Exception("未找到计算机路径文件，请先执行路径生成步骤")

        if not context.get('unified_input_collection_completed'):
            raise Exception("尚未完成全部路径的统一参数收集")

        engine = ExecutionEngine(computer_path_file, context)

        current_path_index = context.get('current_path_index')

        if current_path_index is None:
            raise Exception("未指定要执行的路径索引")

        path_id = current_path_index
        available_paths = engine.list_available_paths()

        # 检查当前路径是否依赖用户此前跳过的参数
        try:
            pending_inputs = engine.collect_user_inputs(path_id)

        except ValueError as e:
            if "__PATH_SKIPPED__" in str(e):
                context['execution_result'] = {
                    'path_id': path_id,
                    'status': 'skipped',
                    'reason': str(e)
                }
                return
            raise

        # 执行阶段不允许再向用户询问参数
        if pending_inputs:
            names = [p['name'] for p in pending_inputs]
            raise ValueError(
                f"路径 {path_id} 仍存在未收集的用户输入参数：{names}"
            )

        print(f"\n{'=' * 40}")
        print(
            f"Executing path {path_id} "
            f"(total of {len(available_paths)} paths)"
        )
        print(f"{'=' * 40}")

        print("\n参数已就绪，开始执行路径...")

        try:
            result = engine.execute_path(path_id)
            summary = engine.get_execution_summary()

            context['execution_result'] = {
                'path_id': path_id,
                'result': result,
                'summary': summary
            }

        except Exception as e:
            raise Exception(f"路径执行失败: {str(e)}")
    # ===== 1113修改结束 =====


class ParameterRegistry:
    """参数注册表 - 全局存储所有参数值"""

    # 🔥 修改：接收context参数
    def __init__(self, context: Dict = None):
        self.registry = {}
        self.context = context or {}
        # 🔥 新增：参数名到ID的映射（用于去重）
        self.name_to_ids = defaultdict(list)
        # 🔥 新增：已经询问过的参数名集合
        self.asked_param_names = set()
        # 🔥 新增：绑定约束触发后，需强制由用户输入的参数名集合
        self.binding_forced_param_names = set()

    def _convert_parameter_value(self, value: Any) -> Any:
        """转换参数值为合适的类型"""
        if value is None:
            return None

        if isinstance(value, (int, float)):
            return value

        if isinstance(value, str):
            try:
                cleaned = value.strip()
                if not cleaned:
                    return None
                # 允许字典/列表型参数作为真正的Python对象传入算子，
                # 例如 replacement_costs: {} 或 {12: 20000.0}。
                if cleaned.startswith(("{", "[")):
                    import ast
                    try:
                        structured_value = ast.literal_eval(cleaned)
                        if isinstance(structured_value, (dict, list)):
                            return structured_value
                    except (ValueError, SyntaxError, TypeError):
                        pass  # 保留原始输入，让算子进行参数有效性检查
                if '.' in cleaned:
                    return float(cleaned)
                else:
                    return int(cleaned)
            except (ValueError, TypeError):
                # print(f"⚠️ 无法转换参数值: '{value}' -> 保持原字符串")
                return value

        return value

    def set_value(self, param_id: str, value: Any, source: str = "unknown"):
        converted_value = self._convert_parameter_value(value)
        self.registry[param_id] = {
            "value": converted_value,
            "source": source,
            "status": "ready"
        }
        # print(f"💾 参数注册: {param_id} = {converted_value} (来源: {source})")

    # 🔥 新增：按参数名设置值（会同时设置所有同名参数）
    def set_value_by_name(self, param_name: str, value: Any, source: str = "unknown"):
        converted_value = self._convert_parameter_value(value)

        # 🔥 只有真正的用户输入才写入跨路径共享缓存
        #    函数计算结果（dict_unpack / function_output）绝不跨路径传播
        if source in ("user_input", "user_override", "cache"):
            user_input_cache = self.context.get('user_input_cache', {})
            user_input_cache[param_name] = converted_value
            self.context['user_input_cache'] = user_input_cache  # 确保引用更新

        # 更新当前路径注册表中所有同名 ID（仍然照常）
        if param_name in self.name_to_ids:
            for param_id in self.name_to_ids[param_name]:
                self.registry[param_id] = {
                    "value": converted_value,
                    "source": source,
                    "status": "ready"
                }

        self.asked_param_names.add(param_name)

    # ================== 👇 复制这段新增代码 👇 ==================
    def mark_unavailable(self, param_name: str, source: str = "user_skipped"):
        """🔥 新增：标记参数为不可用（用户明确跳过）"""
        self.asked_param_names.add(param_name)

        # 利用全局缓存，打上特殊的死亡标记
        user_input_cache = self.context.get('user_input_cache', {})
        user_input_cache[param_name] = "__UNAVAILABLE__"

        # 更新当前注册表里的状态
        if param_name in self.name_to_ids:
            for param_id in self.name_to_ids[param_name]:
                self.registry[param_id] = {
                    "value": None,
                    "source": source,
                    "status": "unavailable"
                }
    # ================== 👆 复制这段新增代码 👆 ==================
    def get_value(self, param_id: str) -> Any:
        if param_id in self.registry and self.registry[param_id]["status"] == "ready":
            return self.registry[param_id]["value"]
        return None

    def is_ready(self, param_id: str) -> bool:
        return param_id in self.registry and self.registry[param_id]["status"] == "ready"

    # 🔥 新增：检查参数名是否已有值（从缓存或已注册）
    def has_value_by_name(self, param_name: str) -> bool:
        # 先检查全局缓存
        user_input_cache = self.context.get('user_input_cache', {})
        if param_name in user_input_cache:
            return True
        # 再检查是否已询问过
        if param_name in self.asked_param_names:
            return True
        return False

    # 🔥 新增：从缓存获取参数值
    def get_value_from_cache(self, param_name: str) -> Any:
        user_input_cache = self.context.get('user_input_cache', {})
        return user_input_cache.get(param_name)

    def _auto_register_default_values(self, path_data: Dict):
        """自动注册有默认值的参数"""

        def process_node(node):
            if isinstance(node, dict):
                if (node.get("type") == "参数" and
                        node.get("has_default_value") == True and
                        node.get("default_value") is not None and
                        not self.is_ready(node["id"]) and
                        self.registry.get(node["id"], {}).get("source") != "auto_from_keyword"):

                    default_value = node["default_value"]
                    param_name = node.get("name", "未知参数")
                    self.set_value(node["id"], default_value, "default_value")
                    # print(f"🔧 自动设置默认值: {param_name} = {default_value}")

                for key in ["输入", "来自"]:
                    if key in node and isinstance(node[key], list):
                        for item in node[key]:
                            process_node(item)
            elif isinstance(node, list):
                for item in node:
                    process_node(item)

        process_node(path_data)

    def _auto_fill_from_condition_keywords(self, path_data: Dict):
        """从条件关键词映射自动填充参数值"""
        # ===== 20260309修改 开始 =====
        # 旧：从 condition_keywords 列表模糊匹配，存在歧义
        # 新：从 condition_keyword_map 字典按参数名直接查值
        condition_keyword_map = self.context.get('condition_keyword_map', {})
        region_info = self.context.get('region_info')

        if not condition_keyword_map and not region_info:
            return

        # 可选参数：未在 map 中指定时自动设为 None，不要求用户输入
        OPTIONAL_PARAMS = ['functional_zone_type', '功能区类型']

        # 收集所有叶子参数，同时建立 name→ids 映射
        params_to_fill = []

        def collect_params(node):
            if isinstance(node, dict):
                if (node.get("type") == "参数" and
                        node.get("is_leaf_parameter") == True and
                        (node.get("requires_user_input") == True or
                         node.get("name") in condition_keyword_map)):

                    params_to_fill.append(node)
                    param_name = node.get("name", "")
                    if param_name:
                        self.name_to_ids[param_name].append(node["id"])
                for key in ["输入", "来自"]:
                    if key in node and isinstance(node[key], list):
                        for item in node[key]:
                            collect_params(item)
            elif isinstance(node, list):
                for item in node:
                    collect_params(item)

        collect_params(path_data)

        for param in params_to_fill:
            param_name = param.get("name", "")
            param_id = param["id"]

            if self.is_ready(param_id):
                continue

            # 先查缓存
            cached_value = self.get_value_from_cache(param_name)

            # ================== 👇 增加这段强力拦截 👇 ==================
            if cached_value == "__UNAVAILABLE__":
                # 🔥 只要在第一阶段发现“死亡印记”，立刻抛出异常，连 set_value 的机会都不给它！
                raise ValueError(f"__PATH_SKIPPED__: 依赖您之前跳过的参数 [{param_name}]")
            # ================== 👆 增加这段强力拦截 👆 ==================
            if cached_value is not None:
                self.set_value(param_id, cached_value, "cache")
                continue

            matched_value = None

            # 1. 地区参数：使用消歧后的 region_info
            if self._is_region_param(param_name):
                if region_info:
                    matched_value = region_info['standard_name']

            # 2. 直接按参数名查 condition_keyword_map
            elif param_name in condition_keyword_map:
                raw_value = condition_keyword_map[param_name]
                # 功能区类型需要转换为数值
                if 'functional_zone' in param_name.lower() or '功能区' in param_name:
                    matched_value = FUNCTIONAL_ZONE_MAPPING.get(raw_value, raw_value)
                else:
                    # 其他类型（电池类型等）直接传递，无需转换
                    matched_value = raw_value

            # 3. 可选参数未指定时设为 None
            if matched_value is None and param_name in OPTIONAL_PARAMS:
                matched_value = None  # 显式标记，触发下面的 set_value

            if matched_value is not None or param_name in OPTIONAL_PARAMS:
                self.set_value(param_id, matched_value, "auto_from_keyword")
                user_input_cache = self.context.get('user_input_cache', {})
                user_input_cache[param_name] = matched_value


    # 🔥 新增：匹配条件关键词到参数值
    def _is_region_param(self, param_name: str) -> bool:
        """判断是否为地区参数"""
        param_name_lower = param_name.lower()
        region_indicators = ['region', '地区', '区域', '市', '县', '省', '城市']
        return any(indicator in param_name_lower for indicator in region_indicators)


    def get_pending_user_inputs(self, path_data: Dict) -> List[Dict]:
        """获取需要用户输入的参数列表 - 🔥 """
        self._auto_register_user_override_params(path_data)
        # 第1阶段：从条件关键词自动填充
        self._auto_fill_from_condition_keywords(path_data)

        # 第2阶段：自动注册有默认值的参数
        self._auto_register_default_values(path_data)

        # 🔥 第2.5阶段：绑定约束检查
        # 若路径包含触发参数（如 length/width），则强制清除绑定参数的默认值
        self._apply_binding_constraints(path_data)

        # 第三阶段：收集仍需用户输入的参数（按名称去重）
        pending_inputs = []
        seen_param_names = set()  # 用于按名称去重

        def find_user_inputs(node):
            if isinstance(node, dict):
                if node.get("type") == "参数":
                    param_name = node.get("name", "未知参数")
                    # 🔥 绑定约束：被强制要求用户输入的参数，忽略 has_default_value 和 requires_user_input 的原始值
                    is_binding_forced = param_name in self.binding_forced_param_names

                if (node.get("type") == "参数" and
                        (node.get("is_leaf_parameter") == True or is_binding_forced) and
                        (node.get("requires_user_input") == True or is_binding_forced) and
                        (node.get("has_default_value") == False or is_binding_forced) and
                        not self.is_ready(node["id"])):
                # if (node.get("type") == "参数" and
                #         node.get("requires_user_input") == True and
                #         node.get("is_leaf_parameter") == True and
                #         node.get("has_default_value") == False and
                #         not self.is_ready(node["id"])):
                    
                    param_name = node.get("name", "未知参数")
                    param_id = node["id"]
                    
                    # 🔥 记录参数名到ID的映射
                    if param_name not in self.name_to_ids:
                        self.name_to_ids[param_name] = []
                    if param_id not in self.name_to_ids[param_name]:
                        self.name_to_ids[param_name].append(param_id)
                    
                    # 🔥 按名称去重
                    if param_name not in seen_param_names:
                        # 🔥 再次检查缓存（可能在其他路径中已输入）
                        cached_value = self.get_value_from_cache(param_name)
                        # ================== 👇 替换这段判断逻辑 👇 ==================
                        if cached_value == "__UNAVAILABLE__":
                            # 🔥 如果发现这个参数之前被用户拒绝过了，直接抛出特定异常，打断当前路径
                            raise ValueError(f"__PATH_SKIPPED__: 依赖您之前跳过的参数 [{param_name}]")

                        elif cached_value is not None:
                            # 从缓存填充所有同名参数
                            for pid in self.name_to_ids[param_name]:
                                self.set_value(pid, cached_value, "cache")
                            # print(f"📦 从缓存填充: {param_name} = {cached_value}")
                        else:
                            seen_param_names.add(param_name)
                            pending_inputs.append({
                                "id": param_id,
                                "name": param_name,
                                "description": node.get("description"),
                                "unit": node.get("unit"),
                                "reference_range": node.get("reference_range"),
                                "current_value": None
                            })


                for key in ["输入", "来自"]:
                    if key in node and isinstance(node[key], list):
                        for item in node[key]:
                            find_user_inputs(item)
            elif isinstance(node, list):
                for item in node:
                    find_user_inputs(item)

        find_user_inputs(path_data)
        return pending_inputs

    def _auto_register_user_override_params(self, path_data: Dict):
        """注册用户直接指定的中间参数（is_user_override=True 的节点）"""

        def process_node(node):
            if isinstance(node, dict):
                if node.get('is_user_override') == True and not self.is_ready(node['id']):
                    self.set_value(node['id'], node.get('user_provided_value'), 'user_override')
                for key in ['输入', '来自']:
                    if key in node and isinstance(node[key], list):
                        for item in node[key]:
                            process_node(item)
            elif isinstance(node, list):
                for item in node:
                    process_node(item)

        process_node(path_data)

    # ===== 绑定约束 开始 =====
    def _apply_binding_constraints(self, path_data: Dict):
        """
        绑定约束检查：若当前路径中同时包含触发参数组（如 pv_module_length/width），
        则强制要求用户也输入绑定参数（如 pv_module_rated_power/efficiency），
        清除知识图谱中这些参数的默认值，防止用户尺寸与 KG 默认功率/效率混用。
        """

        # 第2步：遍历绑定组，检查触发条件
        for group in PARAM_BINDING_GROUPS:
            trigger_params = group['trigger_params']
            forced_params = group['forced_params']

            # if not trigger_params.issubset(user_input_param_names_in_path):
            #     continue  # 未触发，跳过
            trigger_all_provided = all(
                self.get_value_from_cache(p) not in (None, "__UNAVAILABLE__")
                for p in trigger_params
            )
            if not trigger_all_provided:
                continue  # 用户还没填触发参数，本轮跳过

            # 只有 forced_params 里还有参数未就绪，才值得打印和处理
            forced_still_needed = {
                p for p in forced_params
                if self.get_value_from_cache(p) in (None, "__UNAVAILABLE__")
            }
            if not forced_still_needed:
                continue  # 已经全部填好了，静默跳过

            # 第3步：扫描路径，找到强制参数节点，清除默认值并补充 name_to_ids
            # 先扫描，再根据实际结果决定是否打印警告
            forced_before = set(self.binding_forced_param_names)

            # 第3步：扫描路径，找到强制参数节点，清除默认值并补充 name_to_ids
            def process_forced_nodes(node, forced=forced_params):
                if isinstance(node, dict):
                    if node.get("type") == "参数":
                        param_name = node.get("name", "")
                        param_id = node["id"]
                        if param_name in forced:
                            # 补充 name_to_ids 映射（_auto_fill 阶段可能未建立）
                            if param_id not in self.name_to_ids[param_name]:
                                self.name_to_ids[param_name].append(param_id)
                            # 清除已由 _auto_register_default_values 注册的默认值
                            if (param_id in self.registry and
                                    self.registry[param_id].get("source") == "default_value"):
                                del self.registry[param_id]
                                print(f"  🗑️ 已清除 '{param_name}' 的默认值 (id={param_id})")
                            # 标记为绑定强制输入参数
                            self.binding_forced_param_names.add(param_name)

                    for key in ["输入", "来自"]:
                        if key in node and isinstance(node[key], list):
                            for item in node[key]:
                                process_forced_nodes(item, forced)
                elif isinstance(node, list):
                    for item in node:
                        process_forced_nodes(item, forced)

            process_forced_nodes(path_data)

            # 只有当本条路径中真正存在需要追加询问的参数时，才打印提示
            # 只有当本条路径中真正存在需要追加询问的参数时，才打印提示
            # 修复：过滤掉缓存中已有有效值的参数，避免重复打印警告
            newly_forced = self.binding_forced_param_names - forced_before
            newly_forced_need_input = {
                p for p in newly_forced
                if self.get_value_from_cache(p) in (None, "__UNAVAILABLE__")
                   and p not in self.asked_param_names
            }
            if newly_forced_need_input:
                print(f"⚠️  You have provided custom photovoltaic panel dimensions; the dimensions, efficiency, and power must originate from a consistent source.")
                      # f"接下来将追加询问: {newly_forced_need_input}")
    # ===== 绑定约束 结束 =====

class ExecutionPlanner:
    """执行计划器 - 分析依赖关系，确定执行顺序"""

    def __init__(self, parameter_registry: ParameterRegistry):
        self.registry = parameter_registry
        self.dependency_graph = defaultdict(list)
        self.function_nodes = {}

    def build_execution_plan(self, path_data: Dict) -> List[Dict]:
        """构建执行计划"""
        self.dependency_graph.clear()
        self.function_nodes.clear()

        print("🔍 开始构建依赖图...")

        if "来自" in path_data and isinstance(path_data["来自"], list):
            # print(f"📁 找到 {len(path_data['来自'])} 个根节点")
            for i, source_node in enumerate(path_data["来自"]):
                # print(f"  处理根节点 {i + 1}: {source_node.get('type')} - {source_node.get('name')}")
                self._build_dependency_graph(source_node)
        else:
            print("⚠️ 未找到'来自'字段或格式不正确")

        # print(f"📊 依赖图构建完成: {len(self.function_nodes)} 个函数节点")

        execution_order = self._topological_sort()

        print(f"📋 拓扑排序结果: {len(execution_order)} 个函数")
        for i, func in enumerate(execution_order):
            print(f"  {i + 1}. {func.get('name')}")

        return execution_order

    def _build_dependency_graph(self, node, parent_func_id=None):
        """递归构建依赖图"""
        if isinstance(node, dict):
            if node.get("type") == "函数":
                func_id = node["id"]
                func_name = node.get("name", "未知函数")
                self.function_nodes[func_id] = node

                if parent_func_id:
                    parent_name = self.function_nodes[parent_func_id].get('name', '未知函数')
                    # print(f"  🔗 依赖: {func_name} -> {parent_name}")
                    self.dependency_graph[func_id].append(parent_func_id)
                else:
                    print(f"  🎯 根函数: {func_name}")

                if "输入" in node and isinstance(node["输入"], list):
                    for input_param in node["输入"]:
                        self._build_dependency_graph(input_param, func_id)

            elif node.get("type") == "参数":
                if "来自" in node and isinstance(node["来自"], list):
                    for source_func in node["来自"]:
                        self._build_dependency_graph(source_func, parent_func_id)

        elif isinstance(node, list):
            for item in node:
                self._build_dependency_graph(item, parent_func_id)

    def _topological_sort(self) -> List[Dict]:
        """拓扑排序"""
        in_degree = defaultdict(int)

        for func_id in self.function_nodes:
            in_degree[func_id] = 0

        for func_id in self.function_nodes:
            for dependent in self.dependency_graph[func_id]:
                in_degree[dependent] += 1

        print("📊 开始入度统计...")
        for func_id, degree in in_degree.items():
            func_name = self.function_nodes[func_id].get('name', '未知函数')
            # print(f"  {func_name}: 入度 = {degree}")

        queue = deque([func_id for func_id in self.function_nodes if in_degree[func_id] == 0])
        execution_order = []

        print("🔄 开始拓扑排序...")

        while queue:
            current_func_id = queue.popleft()
            current_func = self.function_nodes[current_func_id]
            execution_order.append(current_func)

            for dependent in self.dependency_graph[current_func_id]:
                in_degree[dependent] -= 1
                if in_degree[dependent] == 0:
                    queue.append(dependent)

        if len(execution_order) != len(self.function_nodes):
            print("⚠️ 警告: 可能存在循环依赖")
            remaining_funcs = [func_id for func_id in self.function_nodes
                               if self.function_nodes[func_id] not in execution_order]
            for func_id in remaining_funcs:
                execution_order.append(self.function_nodes[func_id])

        return execution_order


# 🔥 新增：全局变量，用于函数访问 context
_current_parameter_registry = None


class FunctionExecutor:
    def __init__(self, parameter_registry: ParameterRegistry):
        self.registry = parameter_registry
        self.execution_cache = {}

        # 🔥 新增：设置全局变量
        global _current_parameter_registry
        _current_parameter_registry = parameter_registry

    def _make_cache_key(self, func_id: str, input_kwargs: dict) -> tuple:
        """生成缓存key，支持字典和列表类型参数"""
        import json

        serializable_kwargs = {}
        for k, v in input_kwargs.items():
            if isinstance(v, dict):
                serializable_kwargs[k] = json.dumps(v, sort_keys=True)
            elif isinstance(v, list):
                # 🔥 将列表转换为元组（可哈希）
                serializable_kwargs[k] = tuple(v)
            elif isinstance(v, tuple):
                # 元组已经可哈希，直接使用
                serializable_kwargs[k] = v
            else:
                serializable_kwargs[k] = v

        return (func_id, tuple(sorted(serializable_kwargs.items())))

    def _all_outputs_satisfied(self, func_id: str, path_data: Dict):
        if not path_data:
            return False, []

        output_params = []

        def find_output_params(node):

            if isinstance(node, dict):
                        if node.get("type") == "参数" and "来自" in node:
                            for source in node["来自"]:
                                if isinstance(source, dict) and source.get("id") == func_id:
                                    output_params.append({
                                        "id": node["id"],
                                        "name": node.get("name", "未知参数"),
                                    })
                        for key in ["输入", "来自"]:
                            if key in node and isinstance(node[key], list):
                                for item in node[key]:
                                    find_output_params(item)
                            elif isinstance(node, list):
                                for item in node:
                                    find_output_params(item)
        find_output_params(path_data)

        if not output_params:
            return False, []

        all_ready = True
        for p in output_params:
            if self.registry.is_ready(p["id"]):
                continue

            # 🔥 user_input_cache 现在只含用户输入，查它是安全的
            cached_value = self.registry.get_value_from_cache(p["name"])
            if cached_value not in (None, "__UNAVAILABLE__"):
                self.registry.set_value(p["id"], cached_value, "cache")
            else:
                all_ready = False

        return all_ready, output_params


    def execute_function(self, func_node: Dict, path_data: Dict = None) -> Any:
        func_id = func_node["id"]
        func_name = func_node["name"]
        file_path = func_node.get("file_path")

        # ===== 绑定约束跳过检查 开始 =====
        # 若该函数的所有输出参数已由用户直接提供（binding_forced），无需执行
        all_satisfied, satisfied_output_params = self._all_outputs_satisfied(func_id, path_data)
        if all_satisfied:
            print("=" * 30)
            print(f"⏭️ Skipping function: {func_name}（All output parameters have been directly provided by the user; no query required.）")
            skipped_result = {
                p["name"]: self.registry.get_value(p["id"])
                for p in satisfied_output_params
            }
            params_str = ", ".join([f"{k}={v}" for k, v in skipped_result.items()])
            print(f"   User-provided value: {params_str}")
            execution_log = self.registry.context.get('execution_log')
            if execution_log is not None:
                execution_log.append({
                    'status': 'skipped_by_user_input',
                    'path_index': self.registry.context.get('current_path_index'),
                    'function': func_name,
                    'reason': '所有输出参数已由用户直接提供',
                    'result': skipped_result
                })
            return skipped_result
        # ===== 绑定约束跳过检查 结束 =====

        input_kwargs = self._get_function_inputs(func_node)
        cache_key = self._make_cache_key(func_id, input_kwargs)

        if cache_key in self.execution_cache:
            print(f"✓ Using cached results: {func_name}")
            return self.execution_cache[cache_key]

        if not file_path or not os.path.exists(file_path):
            raise FileNotFoundError(f"函数文件不存在: {file_path}")

        try:
            # ===== 统一添加算子所在目录，确保能够导入同目录下的辅助模块 =====
            operator_dir = os.path.dirname(os.path.abspath(file_path))
            if operator_dir not in sys.path:
                sys.path.insert(0, operator_dir)
            # ============================================================
            spec = importlib.util.spec_from_file_location(func_name, file_path)
            module = importlib.util.module_from_spec(spec)

            module.get_parameter_value = self.registry.get_value
            module.set_parameter_value = self.registry.set_value
            module.parameter_registry = self.registry

            spec.loader.exec_module(module)
            func_obj = getattr(module, func_name)
            print("=" * 30)
            print(f"🚀 Executing function: {func_name}")

            # 执行函数获取结果
            result = func_obj(**input_kwargs)

            if result is None:
                raise ValueError(f"❌ 函数 {func_name} 返回了None，无法继续计算。")
            # ===== 1124修改：读取算子执行元数据 =====
            operator_metadata = getattr(module, "EXECUTION_METADATA", {})

            if not isinstance(operator_metadata, dict):
                operator_metadata = {}
            # ===== 1124修改结束 =====
            # 🔥 【核心修改点】：处理字典平铺注册
            if isinstance(result, dict):
                # 1. 将字典中的每一个 Key-Value 对平铺注册到全局缓存和当前注册表中
                for k, v in result.items():
                    # 同时更新 context 缓存（供后续路径参考）和当前注册表（供当前路径下游算子使用）
                    self.registry.set_value_by_name(k, v, f"dict_unpack:{func_name}")

                # 2. 依然执行原有的输出参数注册（为了兼容 KG 中定义的连线）
                output_params_info = self._register_output_parameters(func_id, result, path_data)
            else:
                # 普通非字典结果，走原有的注册逻辑
                output_params_info = self._register_output_parameters(func_id, result, path_data)

            # 缓存结果
            self.execution_cache[cache_key] = result

            # 打印输出信息
            if isinstance(result, dict):
                params_str = ", ".join([f"{k}={v}" for k, v in result.items()])
                print(f"✅ Execution complete. Flattening and registering output parameters ({len(result)} 个)")
            else:
                params_str = ", ".join([f"{p['name']}={result}{p.get('unit', '')}" for p in output_params_info])
                print(f"✅ Execution complete. Registering output parameter ({len(output_params_info)} 个)")

            # ===== 1124修改：记录完整的算子执行信息 =====
            execution_log = self.registry.context.get('execution_log')

            if execution_log is not None:

                # 默认保留实际传入的参数
                logged_inputs = input_kwargs

                # 组件查询算子：将内部默认标记还原为实际用户输入
                if func_name == "query_pv_module_parameters":
                    selection = operator_metadata.get("pv_module_selection", {})

                    if selection:
                        logged_inputs = {
                            "pv_cell_brand": selection.get("requested_brand"),
                            "pv_module_model": selection.get("requested_model"),
                        }

                log_entry = {
                    'status': 'success',
                    'path_index': self.registry.context.get('current_path_index'),
                    'function': func_name,
                    'inputs': logged_inputs,
                    'result': result
                }

                # 只有存在额外执行元数据时才记录
                if operator_metadata:
                    log_entry['metadata'] = operator_metadata

                execution_log.append(log_entry)
            # ===== 1124修改结束 =====
            return result

        except Exception as e:
            print(f"❌ 函数执行失败: {func_name}, 错误: {str(e)}")
            # ===== 20260217修改 开始 =====
            execution_log = self.registry.context.get('execution_log')
            if execution_log is not None:
                execution_log.append({
                    'status': 'error',
                    'path_index': self.registry.context.get('current_path_index'),
                    'function': func_name,
                    'inputs': input_kwargs,
                    'error': str(e)
                })
            # ===== 20260217修改 结束 =====

            raise

    def _register_output_parameters(self, func_id: str, result: Any, path_data: Dict):
        """将函数返回值注册到所有由该函数生成的参数"""
        if path_data is None:
            return []

        output_params = []

        def find_output_params(node):
            if isinstance(node, dict):
                if node.get("type") == "参数" and "来自" in node:
                    for source in node["来自"]:
                        if isinstance(source, dict) and source.get("id") == func_id:
                            output_params.append({
                                "id": node["id"],
                                "name": node.get("name", "未知参数"),
                                "unit": node.get("unit", "")
                            })

                for key in ["输入", "来自"]:
                    if key in node and isinstance(node[key], list):
                        for item in node[key]:
                            find_output_params(item)
            elif isinstance(node, list):
                for item in node:
                    find_output_params(item)

        find_output_params(path_data)

        for param in output_params:
            # self.registry.set_value(param["id"], result, f"function_output:{func_id}")
            value_to_store = result.get(param["name"], result) if isinstance(result, dict) else result
            self.registry.set_value(param["id"], value_to_store, f"function_output:{func_id}")

        return output_params

    def _get_function_inputs(self, func_node: Dict) -> Dict[str, Any]:
        """获取函数的输入参数值"""
        input_kwargs = {}
        if "输入" in func_node and isinstance(func_node["输入"], list):
            for input_param in func_node["输入"]:
                if input_param.get("type") == "参数":
                    param_id = input_param["id"]

                    # 🔥 关键修复：先检查参数是否ready，而不是检查值是否为None
                    if not self.registry.is_ready(param_id):
                        raise ValueError(f"参数未就绪: {input_param.get('name', param_id)}")

                    param_value = self.registry.get_value(param_id)

                    name_in_code = input_param.get("name_in_code")

                    # ===== 1124新增：功能区类型最终转换，防止缓存绕过映射 =====
                    code_names = name_in_code if isinstance(name_in_code, list) else [name_in_code]

                    is_functional_zone_param = (
                            input_param.get("name") in ("functional_zone_type", "功能区类型")
                            or "functional_zone_type" in code_names
                            or "功能区类型" in code_names
                    )

                    if is_functional_zone_param and isinstance(param_value, str):
                        raw_value = param_value.strip()
                        mapped_value = FUNCTIONAL_ZONE_MAPPING.get(raw_value, raw_value)

                        # print(f"🔄 功能区类型最终转换: {raw_value} -> {mapped_value}")

                        param_value = mapped_value
                    # ===== 1124新增结束 =====

                    if isinstance(name_in_code, list):
                        for code_name in name_in_code:
                            if code_name and code_name.strip():
                                input_kwargs[code_name] = param_value
                        # print(f"  🔄 多参数映射: '{input_param.get('name')}' -> {name_in_code} = {param_value}")
                    elif name_in_code:
                        input_kwargs[name_in_code] = param_value
                        # print(f"  🔄 单参数映射: '{input_param.get('name')}' -> '{name_in_code}' = {param_value}")
                    else:
                        knowledge_name = input_param.get('name', f"param_{param_id}")
                        input_kwargs[knowledge_name] = param_value
                        # print(f"  ⚠️ 使用知识图谱参数名: '{knowledge_name}' = {param_value}")

        func_name = func_node["name"]
        file_path = func_node.get("file_path")

        if file_path and os.path.exists(file_path):
            try:
                # ===== 统一添加算子所在目录 =====
                operator_dir = os.path.dirname(os.path.abspath(file_path))
                if operator_dir not in sys.path:
                    sys.path.insert(0, operator_dir)
                # ==============================
                spec = importlib.util.spec_from_file_location(func_name, file_path)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)

                func_obj = getattr(module, func_name)
                import inspect
                func_signature = inspect.signature(func_obj)
                expected_params = list(func_signature.parameters.keys())

                # print(f"  🔍 函数 {func_name} 期望参数: {expected_params}")

                filtered_kwargs = {}
                for param_name in expected_params:
                    if param_name in input_kwargs:
                        filtered_kwargs[param_name] = input_kwargs[param_name]
                    else:
                        print(f"  ⚠️ 警告: 函数需要参数 '{param_name}' 但未在输入中找到")

                # print(f"  ✅ 过滤后参数: {filtered_kwargs}")
                return filtered_kwargs

            except Exception as e:
                print(f"  ⚠️ 无法获取函数签名，使用所有参数: {e}")
                return input_kwargs

        return input_kwargs


class ExecutionEngine:
    """执行引擎 - 主控制器"""

    # 🔥 修改：接收context参数
    def __init__(self, json_file_path: str = "path_result.json", context: Dict = None):
        self.json_file_path = json_file_path
        self.context = context or {}
        # 🔥 修改：传递context给ParameterRegistry
        self.parameter_registry = ParameterRegistry(self.context)
        self.execution_planner = ExecutionPlanner(self.parameter_registry)
        self.function_executor = FunctionExecutor(self.parameter_registry)
        self.paths_data = None

        self._load_paths_data()

    def _load_paths_data(self):
        """加载路径数据"""
        with open(self.json_file_path, 'r', encoding='utf-8') as f:
            self.paths_data = json.load(f)

    def list_available_paths(self) -> List[Dict]:
        """列出所有可用路径"""
        return [
            {
                "path_id": path["path_id"],
                "user_input_params_count": path["user_input_params_count"],
                "description": f"Path {path['path_id']} - requires {path['user_input_params_count']} user input parameters"
            }
            for path in self.paths_data["paths"]
        ]

    def get_path_details(self, path_id: int) -> Optional[Dict]:
        """获取路径详情"""
        for path in self.paths_data["paths"]:
            if path["path_id"] == path_id:
                return path
        return None

    def collect_user_inputs(self, path_id: int) -> List[Dict]:
        """收集用户输入参数"""
        path_data = self.get_path_details(path_id)
        if not path_data:
            raise ValueError(f"路径 {path_id} 不存在")

        pending_inputs = self.parameter_registry.get_pending_user_inputs(path_data)
        return pending_inputs

    # 🔥 修改：同时接收param_id和param_name
    def set_user_input(self, param_id: str, param_name: str, value: Any):
        """设置用户输入值"""
        # 🔥 使用按名称设置，会同时更新缓存和所有同名ID
        self.parameter_registry.set_value_by_name(param_name, value, "user_input")
        # 同时确保当前ID也被设置
        self.parameter_registry.set_value(param_id, value, "user_input")

    def execute_path(self, path_id: int) -> Any:
        """执行指定路径"""
        path_data = self.get_path_details(path_id)
        if not path_data:
            raise ValueError(f"路径 {path_id} 不存在")

        # print(f"\n🎯 参数收集完毕，开始执行路径 {path_id}")

        execution_plan = self.execution_planner.build_execution_plan(path_data)

        # print(f"📋 执行计划 ({len(execution_plan)} 个函数):")

        final_result = None
        for func_node in execution_plan:
            try:
                result = self.function_executor.execute_function(func_node, path_data)
                final_result = result

            except Exception as e:
                print(f"❌ 执行路径失败: {str(e)}")
                raise

        return final_result

    def get_execution_summary(self) -> Dict:
        """获取执行摘要"""
        total_params = len(self.parameter_registry.registry)
        ready_params = sum(1 for param in self.parameter_registry.registry.values()
                           if param["status"] == "ready")
        source_stats = {}
        for param in self.parameter_registry.registry.values():
            source = param.get("source", "unknown")
            source_stats[source] = source_stats.get(source, 0) + 1
        return {
            "total_parameters": total_params,
            "ready_parameters": ready_params,
            "pending_parameters": total_params - ready_params,
            "executed_functions": len(self.function_executor.execution_cache),
            "parameter_sources": source_stats
        }
