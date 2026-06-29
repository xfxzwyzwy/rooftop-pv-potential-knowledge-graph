# Pipeline/src/ApplicationSteps/step2_path_generation_for_computer.py
import json
from py2neo import Graph
from collections import defaultdict
from itertools import product

class PathGenerationStep:
    """Step2: 路径生成"""
    
    def get_step_name(self):
        return "Path generation"

    def execute(self, context):
        all_matches = context.get('all_matches', [])
        start_node_id = context.get('start_node_id')  # 从context获取当前尝试的节点

        if not start_node_id:
            raise Exception("未设置起始节点ID")

        # 找到当前节点的信息
        current_match = None
        for match in all_matches:
            if match["parameter_id"] == start_node_id:
                current_match = match
                break

        if not current_match:
            raise Exception(f"未找到节点ID: {start_node_id}")

        print(f"📊 处理起始节点: {current_match['parameter_name']} (ID: {start_node_id})")

        try:
            config = context.get('config')
            # result_json = query_paths_to_json(start_node_id, config)
            condition_keyword_map = context.get('condition_keyword_map', {})
            result_json = query_paths_to_json(start_node_id, config, condition_keyword_map)
            # 如果成功找到路径，保存并更新context
            output_file = context['computer_path_file']
            with open(output_file, "w", encoding="utf-8") as f:
                f.write(result_json)
            # print(f"✅ 路径已保存: {output_file}")
            context['computer_path_result'] = json.loads(result_json)
            return  # 成功找到路径，正常返回
        except Exception as e:
            # 当前节点失败，直接抛出异常让main函数处理
            raise Exception(f"节点 {current_match['parameter_name']} 路径生成失败: {str(e)}")

def query_paths_to_json(start_node_id, config, condition_keyword_map=None):
    # 连接Neo4j数据库
    # graph = Graph("bolt://localhost:7687", auth=("neo4j", "Scizwy99"))
    graph = Graph(
        config.get('neo4j_uri'),
        auth=(config.get('neo4j_user'), config.get('neo4j_password'))
    )

    # 获取起始节点
    # start_node_query = "MATCH (n:Merge) WHERE n.ID = $start_id RETURN n, labels(n)"
    start_node_query = "MATCH (n:参数) WHERE n.ID = $start_id RETURN n, labels(n)"
    start_result = graph.run(start_node_query, start_id=start_node_id).data()

    # print(f"\n=== 调试信息 ===")
    # print(f"1. 查询起始节点: {start_node_id}")
    # print(f"   查询结果数量: {len(start_result)}")

    if not start_result:
        print(f"❌ 未找到起始节点: {start_node_id}")
        return None

    start_node = start_result[0]['n']
    start_labels = start_result[0]['labels(n)']
    # print(f"✓ 找到起始节点: {start_node.get('name', 'unknown')}, 标签: {start_labels}")

    # 从起始节点开始，查找能生成它的函数
    # 关系方向：参数 -[:来自]-> 函数
    from_query = """
    MATCH (param:参数)-[:来自]->(func:函数)
    WHERE param.ID = $node_id
    RETURN func
    """
    # print(f"\n2. 查询起始参数的来源函数")
    # start_node_id="Merge_参数_1763310239611" #张雯悦
    from_results = graph.run(from_query, node_id=start_node_id).data()
    # print(f"   查询结果数量: {len(from_results)}")

    if from_results:
        for i, func_record in enumerate(from_results):
            func = func_record['func']
            # print(f"   - 函数 {i + 1}: {func.get('name', 'unknown')} (ID: {func['ID']})")

    if not from_results:
        print(f"❌ 起始参数没有找到任何来源函数")
        raise Exception(f"起始参数 {start_node_id} 没有找到任何来源函数")

    # 展开所有路径
    # print(f"\n3. 展开所有路径组合:")
    all_paths = []
    path_id = 1
    # 🔧 关键修复：获取 start_node 的完整信息
    start_param_query = """
    MATCH (n:参数) 
    WHERE n.ID = $node_id 
    RETURN n, 
           n.参数描述 as description,
           n.参数单位 as unit,
           n.name_in_code as name_in_code
    """
    start_param_result = graph.run(start_param_query, node_id=start_node_id).data()

    if not start_param_result:
        print(f"❌ 无法获取起始参数详细信息")
        start_param_info = {
            "id": start_node_id,
            "type": "参数",
            "name": start_node.get('name', '未知参数'),
            "unit": ""
        }
    else:
        start_param_node = start_param_result[0]['n']
        start_param_info = {
            "id": start_node_id,
            "type": "参数",
            "name": start_param_node.get('name', '未知参数'),
            "name_in_code": start_param_result[0].get('name_in_code'),
            "description": start_param_result[0].get('description'),
            "unit": start_param_result[0].get('unit', ''),
            "requires_user_input": False,
            "is_leaf_parameter": False,
            "has_default_value": False
        }

    # 对每个来源函数，展开所有可能的路径
    for func_record in from_results:
        func = func_record['func']
        # print(f"\n   处理来源函数: {func.get('name', 'unknown')} (ID: {func['ID']})")

        # 展开这个函数的所有路径变体
        func_variants = expand_function_paths(graph, func['ID'], depth=0, condition_keyword_map=condition_keyword_map)
        # print(f"   该函数展开为 {len(func_variants)} 个路径变体")

        # 每个变体都是一条独立的路径
        for variant in func_variants:
            # 🔧 关键修复：将 start_node 包装为参数节点，函数放在其"来自"字段中
            wrapped_start_node = start_param_info.copy()
            wrapped_start_node["来自"] = [variant]  # 生成该参数的函数

            path_data = {
                "path_id": path_id,
                "user_input_params_count": calculate_user_input_count([wrapped_start_node]),
                "来自": [wrapped_start_node]  # ✅ 放入完整的参数节点
            }
            all_paths.append(path_data)
            # print(f"   ✓ 路径 {path_id} 生成，需要 {path_data['user_input_params_count']} 个用户输入参数")
            path_id += 1


    # 构建最终JSON
    result_json = {
        "start_node": start_node_id,
        "total_paths": len(all_paths),
        "paths": all_paths
    }

    json_str = json.dumps(result_json, ensure_ascii=False, indent=2)
    return json_str


def expand_function_paths(graph, func_id, depth=0, max_depth=20, condition_keyword_map=None):
    """
    展开一个函数的所有可能路径变体（基于输入参数的不同来源组合）
    返回：函数节点的列表，每个节点代表一种输入参数组合
    """
    indent = "  " * depth

    if depth >= max_depth:
        print(f"{indent}⚠️ 达到最大深度")
        return []

    # 获取函数节点信息
    # func_query = "MATCH (n:Merge:函数) WHERE n.ID = $func_id RETURN n"
    # 获取函数节点信息时，同时获取算子文件路径
    func_query = """
    MATCH (n:函数) 
    WHERE n.ID = $func_id
    RETURN n, n.`算子文件路径` as file_path
    """
    func_result = graph.run(func_query, func_id=func_id).data()

    if not func_result:
        return []

    func = func_result[0]['n']

    # 函数节点基础信息
    func_node_base = {
        "id": func['ID'],
        "type": "函数",
        "name": func.get('name', ''),
        "file_path": func_result[0].get('file_path')
    }

    # 查询函数的输入参数: 函数 -[:输入]-> 参数
    input_query = """
    MATCH (func:函数)-[:输入]->(param:参数)
    WHERE func.ID = $func_id
    RETURN param
    """
    input_results = graph.run(input_query, func_id=func_id).data()

    if not input_results:
        # 函数没有输入参数，直接返回
        return [func_node_base]

    # print(f"{indent}  函数 {func.get('name', '')} 有 {len(input_results)} 个输入参数")

    # 对每个输入参数，获取所有可能的变体（不同来源）
    param_variations = []
    for i, param_record in enumerate(input_results):
        param = param_record['param']
        # print(f"{indent}    参数 {i + 1}: {param.get('name', '')}")

        # 展开这个参数的所有可能版本
        param_variants = expand_param_paths(graph, param['ID'], depth + 1, condition_keyword_map=condition_keyword_map)
        # print(f"{indent}      → {len(param_variants)} 个版本")
        param_variations.append(param_variants)

    # 计算所有输入参数的笛卡尔积
    all_combinations = list(product(*param_variations))
    # print(f"{indent}  笛卡尔积: {len(all_combinations)} 种组合")
    all_combinations = _filter_valid_combinations(all_combinations, graph)

    # 为每个组合生成一个函数节点
    result = []
    for combo in all_combinations:
        func_node = func_node_base.copy()
        func_node["输入"] = list(combo)
        result.append(func_node)

    return result


def expand_param_paths(graph, param_id, depth=0, max_depth=20, condition_keyword_map=None):
    """
    展开一个参数的所有可能版本（基于不同的来源函数）
    返回：参数节点的列表
    """
    indent = "  " * depth

    if depth >= max_depth:
        return []

    # 获取参数节点信息
    # param_query = "MATCH (n:Merge:参数) WHERE n.ID = $param_id RETURN n"
    # 获取参数节点信息 - 增强版，获取所有属性
    param_query = """
    MATCH (n:参数) 
    WHERE n.ID = $param_id 
    RETURN n, 
           n.参数描述 as description,
           n.参数单位 as unit,
           n.参数默认值 as default_value,
           n.name_in_code as name_in_code
    """
    param_result = graph.run(param_query, param_id=param_id).data()

    if not param_result:
        return []

    param = param_result[0]['n']
    default_value = param_result[0].get('default_value')

    # 修复：统一使用正确的默认值判断逻辑
    has_default = default_value is not None and default_value != ""


    # 参数节点基础信息
    param_node_base = {
        "id": param['ID'],
        "type": "参数",
        "name": param.get('name', ''),
        "name_in_code": param_result[0].get('name_in_code'),
        "description": param_result[0].get('description'),
        "unit": param_result[0].get('unit'),
        "default_value": default_value,
        "has_default_value": has_default
    }

    # 新增：用户在条件关键词中直接给了该参数的值，不再展开来源函数
    if condition_keyword_map:
        param_name = param_node_base.get('name', '')
        if param_name in condition_keyword_map:
            param_node_base['requires_user_input'] = False
            param_node_base['is_leaf_parameter'] = True
            param_node_base['has_default_value'] = True
            param_node_base['user_provided_value'] = condition_keyword_map[param_name]
            param_node_base['is_user_override'] = True
            return [param_node_base]

    # 查询参数的来源函数: 参数 -[:来自]-> 函数

    from_query = """
    MATCH (param:参数)-[:来自]->(func:函数)
    WHERE param.ID = $param_id
    RETURN func
    """
    from_results = graph.run(from_query, param_id=param_id).data()

    if not from_results:
        # 叶子参数，判断是否需要用户输入
        default_value = param_result[0].get('default_value')
        # 修复：空字符串、None、空值都视为没有默认值
        has_default = default_value is not None and default_value != ""



        param_node_base["requires_user_input"] = not has_default
        param_node_base["is_leaf_parameter"] = True
        param_node_base["has_default_value"] = has_default

        return [param_node_base]

    # print(f"{indent}参数 {param.get('name', '')} 有 {len(from_results)} 个来源函数")

    # 参数不需要用户输入
    param_node_base["requires_user_input"] = False
    param_node_base["is_leaf_parameter"] = False

    # 为每个来源函数生成参数版本
    result = []
    for i, func_record in enumerate(from_results):
        func = func_record['func']
        # print(f"{indent}  来源函数 {i + 1}: {func.get('name', '')}")

        # 展开这个来源函数的所有可能路径
        func_variants = expand_function_paths(graph, func['ID'], depth + 1, condition_keyword_map=condition_keyword_map)

        # 为每个函数变体生成一个参数节点
        for func_variant in func_variants:
            param_node = param_node_base.copy()
            param_node["来自"] = [func_variant]
            result.append(param_node)

    return result


def calculate_user_input_count(structure):
    """
    递归计算路径中需要用户输入的参数数量
    """
    count = 0

    def traverse(node):
        nonlocal count
        if isinstance(node, dict):
            # 统计真正需要用户输入的参数（叶子参数且无默认值）
            if (node.get("type") == "参数" and
                    node.get("requires_user_input") == True and
                    node.get("is_leaf_parameter") == True and
                    node.get("has_default_value") == False):
            # # 只统计类型为"参数"且requires_user_input为True的节点
            # if (node.get("type") == "参数" and
            #         node.get("requires_user_input") == True):
                count += 1

            # 递归遍历"输入"和"来自"字段
            for key in ["输入", "来自"]:
                if key in node and isinstance(node[key], list):
                    for item in node[key]:
                        traverse(item)
        elif isinstance(node, list):
            for item in node:
                traverse(item)

    traverse(structure)
    return count
def _filter_valid_combinations(combinations, graph):
    """过滤掉存在跨数据源混搭的组合（递归采集全树所有层级）"""

    def collect_all_param_sources(node, param_source):
        """递归采集子树中所有 param_name -> source_func_id 映射"""
        if isinstance(node, dict):
            if node.get("type") == "参数" and "来自" in node and node["来自"]:
                source_func_id = node["来自"][0]["id"]
                param_name = node.get("name", "")
                if param_name:
                    param_source[param_name] = source_func_id
                # 继续递归进 来自 的函数节点
                for child in node["来自"]:
                    collect_all_param_sources(child, param_source)
            else:
                for key in ["输入", "来自"]:
                    if key in node and isinstance(node[key], list):
                        for child in node[key]:
                            collect_all_param_sources(child, param_source)
        elif isinstance(node, list):
            for child in node:
                collect_all_param_sources(child, param_source)

    valid = []
    for combo in combinations:
        # 递归采集整个 combo 子树的所有 param->func 映射
        param_source = {}
        for param_node in combo:
            collect_all_param_sources(param_node, param_source)

        # 对每个出现的 func_id，查它的完整输出集，检查一致性
        is_valid = True
        checked_funcs = set()
        for param_name, func_id in param_source.items():
            if func_id in checked_funcs:
                continue
            checked_funcs.add(func_id)

            output_results = graph.run(
                "MATCH (p:参数)-[:来自]->(f:函数) WHERE f.ID = $func_id RETURN p.name as name",
                func_id=func_id
            ).data()
            func_outputs = {r["name"] for r in output_results}

            overlap = func_outputs & set(param_source.keys())
            for overlapping_param in overlap:
                if param_source[overlapping_param] != func_id:
                    is_valid = False
                    break

            if not is_valid:
                break

        if is_valid:
            valid.append(combo)

    return valid