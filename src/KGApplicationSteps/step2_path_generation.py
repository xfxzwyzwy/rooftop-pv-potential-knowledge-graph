# Pipeline/src/ApplicationSteps/step2_path_generation_for_computer.py
import json
from py2neo import Graph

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

    # 一次查询内共享：循环告警去重、函数输出缓存（不跨请求缓存数据库内容）
    warned_cycles = set()
    output_cache = {}

    # 对每个来源函数，展开所有可能的路径
    for func_record in from_results:
        func = func_record['func']
        # print(f"\n   处理来源函数: {func.get('name', 'unknown')} (ID: {func['ID']})")

        # 展开这个函数的所有路径变体
        func_variants = expand_function_paths(
            graph, func['ID'], depth=0, condition_keyword_map=condition_keyword_map,
            active_nodes=frozenset({('参数', start_node_id)}),
            warned_cycles=warned_cycles, output_cache=output_cache,
        )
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
            # 路径级终检：同一条路径里，同一参数被两个及以上不同算子产出 → 整条遗弃。
            conflict = _reject_duplicate_output_producers(path_data, graph, output_cache)
            if conflict is not None:
                # print(f"⚠️ 路径因参数「{conflict}」存在多个产出算子被弃")
                continue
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


def _warn_cycle(node_type, node_id, warned_cycles):
    """同一查询中只报告一次同一个循环节点；不影响其他合法分支。"""
    key = (node_type, node_id)
    if key not in warned_cycles:
        print(f"⚠️ 已剪除循环依赖：{node_type} {node_id}")
        warned_cycles.add(key)


def _as_leaf_parameter(param_node, has_default):
    """保留原路径JSON的叶子参数字段约定。"""
    leaf = param_node.copy()
    leaf['requires_user_input'] = not has_default
    leaf['is_leaf_parameter'] = True
    leaf['has_default_value'] = has_default
    return leaf


def expand_function_paths(graph, func_id, depth=0, max_depth=20,
                          condition_keyword_map=None, active_nodes=None,
                          warned_cycles=None, output_cache=None):
    """展开函数的输入依赖；对当前递归栈做循环检测，并逐项剪枝不一致来源。"""
    if active_nodes is None:
        active_nodes = frozenset()
    if warned_cycles is None:
        warned_cycles = set()
    if output_cache is None:
        output_cache = {}

    if ('函数', func_id) in active_nodes:
        _warn_cycle('函数', func_id, warned_cycles)
        return []
    if depth >= max_depth:
        print(f"⚠️ 达到最大深度 {max_depth}：函数 {func_id}，已跳过本分支")
        return []

    func_query = """
    MATCH (n:函数)
    WHERE n.ID = $func_id
    RETURN n, n.`算子文件路径` as file_path
    """
    func_result = graph.run(func_query, func_id=func_id).data()
    if not func_result:
        return []

    func = func_result[0]['n']
    func_node_base = {
        'id': func['ID'],
        'type': '函数',
        'name': func.get('name', ''),
        'file_path': func_result[0].get('file_path'),
    }

    input_query = """
    MATCH (func:函数)-[:输入]->(param:参数)
    WHERE func.ID = $func_id
    RETURN param
    """
    input_results = graph.run(input_query, func_id=func_id).data()
    if not input_results:
        return [func_node_base]

    current_stack = active_nodes | {('函数', func_id)}
    param_variations = []
    for param_record in input_results:
        param_variants = expand_param_paths(
            graph, param_record['param']['ID'], depth + 1, max_depth,
            condition_keyword_map=condition_keyword_map,
            active_nodes=current_stack, warned_cycles=warned_cycles,
            output_cache=output_cache,
        )
        if not param_variants:
            # 该必需输入无法取得，当前函数没有可执行的完整变体。
            return []
        param_variations.append(param_variants)

    # 不再先构造全部笛卡尔积；每增加一个输入来源就检查一致性并剪枝。
    # 这避免在经济评价同时依赖发电量与装机容量时生成大量无效交叉组合。
    valid_prefixes = [()]
    for variations in param_variations:
        next_prefixes = []
        for prefix in valid_prefixes:
            for candidate in variations:
                combined = prefix + (candidate,)
                if _combination_is_consistent(combined, graph, output_cache):
                    next_prefixes.append(combined)
        valid_prefixes = next_prefixes
        if not valid_prefixes:
            return []

    result = []
    for combo in valid_prefixes:
        # LCOE输入的装机容量和年发电量必须对应相同的安装方案。
        if not _annual_capacity_inputs_match(combo):
            continue
        func_node = func_node_base.copy()
        func_node['输入'] = list(combo)
        result.append(func_node)
    return result


def expand_param_paths(graph, param_id, depth=0, max_depth=20,
                       condition_keyword_map=None, active_nodes=None,
                       warned_cycles=None, output_cache=None):
    """展开参数来源；用户显式输入优先；避免递归环和环状来源无限展开。"""
    if active_nodes is None:
        active_nodes = frozenset()
    if warned_cycles is None:
        warned_cycles = set()
    if output_cache is None:
        output_cache = {}

    if ('参数', param_id) in active_nodes:
        _warn_cycle('参数', param_id, warned_cycles)
        return []
    if depth >= max_depth:
        print(f"⚠️ 达到最大深度 {max_depth}：参数 {param_id}，已跳过本分支")
        return []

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
    has_default = default_value is not None and default_value != ''
    param_node_base = {
        'id': param['ID'],
        'type': '参数',
        'name': param.get('name', ''),
        'name_in_code': param_result[0].get('name_in_code'),
        'description': param_result[0].get('description'),
        'unit': param_result[0].get('unit'),
        'default_value': default_value,
        'has_default_value': has_default,
    }

    # 完全保留原有的用户显式覆盖优先级。
    param_name = param_node_base.get('name', '')
    if condition_keyword_map and param_name in condition_keyword_map:
        param_node_base['requires_user_input'] = False
        param_node_base['is_leaf_parameter'] = True
        param_node_base['has_default_value'] = True
        param_node_base['user_provided_value'] = condition_keyword_map[param_name]
        param_node_base['is_user_override'] = True
        return [param_node_base]

    from_query = """
    MATCH (param:参数)-[:来自]->(func:函数)
    WHERE param.ID = $param_id
    RETURN func
    """
    from_results = graph.run(from_query, param_id=param_id).data()
    if not from_results:
        return [_as_leaf_parameter(param_node_base, has_default)]

    current_stack = active_nodes | {('参数', param_id)}
    param_node_base['requires_user_input'] = False
    param_node_base['is_leaf_parameter'] = False

    result = []
    has_direct_cycle = False
    for func_record in from_results:
        source_func_id = func_record['func']['ID']
        if ('函数', source_func_id) in current_stack:
            has_direct_cycle = True
            _warn_cycle('函数', source_func_id, warned_cycles)
            continue

        func_variants = expand_function_paths(
            graph, source_func_id, depth + 1, max_depth,
            condition_keyword_map=condition_keyword_map,
            active_nodes=current_stack, warned_cycles=warned_cycles,
            output_cache=output_cache,
        )
        for func_variant in func_variants:
            param_node = param_node_base.copy()
            param_node['来自'] = [func_variant]
            result.append(param_node)

    if result:
        return result

    # 例如经济评价算子既以 electricity_price 为输入又将它作为输出，
    # 图谱可能产生 electricity_price -> 经济评价 -> electricity_price 的自环。
    # 无其他无环来源时，把这个输入视为必须由用户提供的叶子参数，
    # 而不是让一个自环阻塞全部经济评价路径。
    if has_direct_cycle:
        return [_as_leaf_parameter(param_node_base, has_default)]
    return []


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
def _node_signature(node):
    """按照上游算子及其输入形成稳定签名，区分同一算子的不同计算方案。"""
    kind = node.get('type')
    if kind == '函数':
        inputs = node.get('输入', [])
        fingerprints = [
            (str(p.get('name', p.get('id', ''))), _node_signature(p))
            for p in inputs
        ]
        return ('函数', str(node.get('id')), tuple(sorted(fingerprints, key=repr)))
    if kind == '参数':
        sources = node.get('来自') or []
        if sources:
            return ('参数', str(node.get('name', '')),
                    tuple(sorted((_node_signature(f) for f in sources), key=repr)))
        return ('叶子参数', str(node.get('name', '')),
                bool(node.get('is_user_override')),
                repr(node.get('user_provided_value')) if node.get('is_user_override')
                else repr(node.get('default_value')))
    raise ValueError(f"未知节点类型: {kind}")


def _collect_subtree_nodes(node, param_versions, func_versions):
    """保存每次出现的参数/函数版本，不再用 dict 覆盖同名参数的其他来源。"""
    if isinstance(node, dict):
        kind = node.get('type')
        if kind == '参数':
            name = node.get('name', '')
            if name:
                param_versions.setdefault(name, []).append((node, _node_signature(node)))
        elif kind == '函数':
            fid = node.get('id')
            if fid is not None:
                func_versions.setdefault(fid, []).append(_node_signature(node))
        for field in ('输入', '来自'):
            for item in node.get(field, []):
                _collect_subtree_nodes(item, param_versions, func_versions)
    elif isinstance(node, (tuple, list)):
        for item in node:
            _collect_subtree_nodes(item, param_versions, func_versions)


def _combination_is_consistent(combo, graph, output_cache):
    """检查共同依赖完整来源一致，以及同一算子多输出的源一致。"""
    param_versions = {}
    func_versions = {}
    _collect_subtree_nodes(combo, param_versions, func_versions)

    # 同名参数在两棵分支中反复出现时，必须是同一个上游计算方案。
    # 例如两次 installable_pv_panel_area 都来自同一个布局算子，
    # 但一个用 Hay 倾角、一个用 Liu-Jordan 倾角，也不能视为相同来源。
    for occurrences in param_versions.values():
        if len({version for _, version in occurrences}) > 1:
            return False

    # 同一个函数算子若出现在两个分支中，输入来源亦须一致。
    for versions in func_versions.values():
        if len(set(versions)) > 1:
            return False

    # 多输出函数的其他输出也有来源约束。例如倾角、年/小时辐射
    # 由同一个 Hay/Liu-Jordan 调用给出，禁止从两个模型交叉取值。
    actual_producers = {}
    for name, occurrences in param_versions.items():
        for node, _ in occurrences:
            for func in node.get('来自', []):
                actual_producers.setdefault(name, set()).add(func['id'])

    for func_id in func_versions:
        if func_id not in output_cache:
            rows = graph.run(
                'MATCH (p:参数)-[:来自]->(f:函数) '
                'WHERE f.ID = $func_id RETURN p.name as name',
                func_id=func_id,
            ).data()
            output_cache[func_id] = {row['name'] for row in rows if row.get('name')}
        for name in output_cache[func_id]:
            # 只约束当前路径中实际由算子计算的参数；用户自报参数是叶子。
            if name in actual_producers and func_id not in actual_producers[name]:
                return False
    return True



def _ensure_function_outputs(graph, func_id, output_cache):
    """取某算子在图谱中的全部输出参数名（惰性缓存，与一致性判据同一 Cypher 口径）。"""
    if func_id not in output_cache:
        rows = graph.run(
            'MATCH (p:参数)-[:来自]->(f:函数) '
            'WHERE f.ID = $func_id RETURN p.name as name',
            func_id=func_id,
        ).data()
        output_cache[func_id] = {row['name'] for row in rows if row.get('name')}
    return output_cache[func_id]


def _collect_function_ids(node, func_ids):
    """收集一条路径中出现的全部算子 ID（按 ID 去重）。"""
    if isinstance(node, dict):
        if node.get('type') == '函数':
            fid = node.get('id')
            if fid is not None:
                func_ids.add(fid)
        for field in ('输入', '来自'):
            for item in node.get(field, []):
                _collect_function_ids(item, func_ids)
    elif isinstance(node, (list, tuple)):
        for item in node:
            _collect_function_ids(item, func_ids)


def _reject_duplicate_output_producers(path, graph, output_cache):
    """路径级终检：同一条路径里，某个参数不允许被两个及以上不同算子产出。

    命中返回冲突的参数名（供日志），否则返回 None。

    定位：这是 _combination_is_consistent 之外的兜底闸。局部判据只看得见作为
    组合成员的参数，够不到"成对绑定算子被拆一半、另一半在跨层被别的算子重算"
    这种纵向缺口（被拆走的另一半不在 combo 成员里，actual_producers 查不到）。
    本函数站在整条路径的高度回看：只要任一参数的产出算子 ID 数 >= 2，即判弃。

    产出者按算子 ID 计数，因此：
      - 同一算子在不同分支重复出现，只算一个产出者，正常"共用"不受影响；
      - 仅拦截"一个参数被两个不同算子各算一遍"的杂交路径。
    """
    func_ids = set()
    _collect_function_ids(path, func_ids)

    producers = {}
    for func_id in func_ids:
        for name in _ensure_function_outputs(graph, func_id, output_cache):
            producers.setdefault(name, set()).add(func_id)

    for name, prods in producers.items():
        if len(prods) >= 2:
            return name
    return None


def _descendant_param_names(node):
    """某一支计算链中实际出现过哪些参数名。"""
    names = set()
    def walk(n):
        if isinstance(n, dict):
            if n.get('type') == '参数' and n.get('name'):
                names.add(n['name'])
            for field in ('输入', '来自'):
                for child in n.get(field, []):
                    walk(child)
        elif isinstance(n, (list, tuple)):
            for child in n:
                walk(child)
    walk(node)
    return names


def _annual_capacity_inputs_match(combo):
    """仅当同一函数同时依赖发电量和容量时检查物理计算来源的对应性。"""
    inputs = {p.get('name'): p for p in combo if p.get('type') == '参数'}
    annual = inputs.get('annual_electricity_generation')
    capacity = inputs.get('installed_capacity')
    if annual is None or capacity is None:
        return True

    # 两个参数都由用户明确给定时不干预；由用户明确覆盖的单一参数
    # 与另一个计算值之间也无法在图谱层验证物理匹配，由用户负责核验。
    if annual.get('is_user_override') or capacity.get('is_user_override'):
        return True
    if not annual.get('来自') or not capacity.get('来自'):
        return True

    energy_deps = _descendant_param_names(annual)
    capacity_deps = _descendant_param_names(capacity)
    # 容量法发电量应包含 installed_capacity 这一共同来源；
    # 面积法发电量则通过 installable_pv_panel_area 与容量路线对应。
    return bool((energy_deps & capacity_deps) &
                {'installed_capacity', 'installable_pv_panel_area', 'estimated_installable_pv_panel_area'})


def _filter_valid_combinations(combinations, graph, output_cache=None):
    """保留兼容入口：返回来源完全一致的组合。"""
    if output_cache is None:
        output_cache = {}
    return [combo for combo in combinations
            if _combination_is_consistent(combo, graph, output_cache)
            and _annual_capacity_inputs_match(combo)]
