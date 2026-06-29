"""
算子代码抽取与融合入库程序
功能：
1. 从 data/preset/ 目录抽取算子代码信息（calc_* 和 query_* 文件）
2. 生成中间 ER 文件到 data/output/operators/
3. 参数融合（与数据库中所有已存在参数融合）
4. 入库到 Neo4j

使用方法：
- 不指定文件：python operator_extract_and_merge.py
  处理所有文件，生成 operator_ER_all.txt

- 指定文件：python operator_extract_and_merge.py calc_example.py
  只处理指定文件，生成 operator_ER_calc_example.txt
"""

import os
import re
import sys
import json
import argparse
from pathlib import Path

# 添加项目根目录到 Python 路径
project_root = os.path.dirname(os.path.abspath(__file__))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from config import get_config
from dashscope import Generation
from openai import OpenAI
from src.utils.neo4j_manager import Neo4jManager
from src.utils.embedding_manager import EmbeddingManager
from src.utils.er_parser import ERParser


class OperatorExtractor:
    """算子代码信息提取器"""

    def __init__(self, config):
        """初始化提取器"""
        self.config = config
        self.preset_dir = config['preset_dir']
        self.output_dir = os.path.join(config['data_dir'], 'output', 'operators')

        # 确保输出目录存在
        os.makedirs(self.output_dir, exist_ok=True)

        os.environ['DASHSCOPE_API_KEY'] = config['dashscope_api_key']

    def scan_files(self, specific_file=None):
        """
        扫描算子文件

        Args:
            specific_file: 指定的文件名，如果为 None 则扫描所有文件

        Returns:
            文件路径列表
        """
        files = []
        preset_path = Path(self.preset_dir)

        if not preset_path.exists():
            print(f"⚠️ 警告：目录不存在 {self.preset_dir}")
            return files

        if specific_file:
            # 处理指定文件
            file_path = preset_path / specific_file
            if file_path.exists() and file_path.suffix == '.py':
                if file_path.name.startswith('calc_') or file_path.name.startswith('query_'):
                    files.append(file_path)
                    print(f"✓ 找到指定文件: {file_path.name}")
                else:
                    print(f"⚠️ 警告：文件名不符合规范（需要 calc_ 或 query_ 开头）: {specific_file}")
            else:
                print(f"⚠️ 警告：文件不存在或非 Python 文件: {specific_file}")
        else:
            # 扫描所有文件
            for file in preset_path.glob('*.py'):
                if file.name.startswith('calc_') or file.name.startswith('query_'):
                    files.append(file)
                    print(f"✓ 找到文件: {file.name}")

        return files

    def check_has_register_operator(self, file_path):
        """检查文件是否包含 @register_operator 装饰器"""
        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read()
        return '@register_operator' in content

    def extract_from_file(self, file_path):
        """调用 Qwen API 从代码文件中提取函数和参数信息"""

        with open(file_path, 'r', encoding='utf-8') as f:
            code_content = f.read()

        prompt_file = os.path.join(
            self.config['prompts_dir'],
            'code_er_extraction_prompt.txt'
        )

        try:
            with open(prompt_file, 'r', encoding='utf-8') as f:
                prompt_template = f.read()
        except FileNotFoundError:
            print(f"❌ 提示词文件不存在: {prompt_file}")
            return None

        # 使用 replace 避免 format 错误
        full_prompt = prompt_template.replace("{code_content}", code_content)

        # 使用 OpenAI 客户端
        try:
            client = OpenAI(
                api_key=self.config['dashscope_api_key'],
                base_url="https://dashscope.aliyuncs.com/compatible-mode/v1"
            )

            completion = client.chat.completions.create(
                model=self.config.get('extraction_model', 'qwen-turbo'),
                messages=[
                    {'role': 'system', 'content': '你是一个专业的代码分析助手，擅长从Python代码中提取结构化信息。'},
                    {'role': 'user', 'content': full_prompt}
                ],
                temperature=self.config.get('extraction_temperature', 0.1),
                max_tokens=self.config.get('extraction_max_tokens', 4000)
            )

            result_text = completion.choices[0].message.content.strip()

            if '```json' in result_text:
                result_text = result_text.split('```json')[1].split('```')[0].strip()
            elif '```' in result_text:
                result_text = result_text.split('```')[1].split('```')[0].strip()

            result = json.loads(result_text)
            return result

        except Exception as e:
            print(f"❌ API 调用失败: {e}")
            import traceback
            traceback.print_exc()
            return None

    def generate_er_content(self, extracted_data_list, file_paths):
        """
        生成 ER 文件内容

        Args:
            extracted_data_list: 提取的数据列表
            file_paths: 对应的文件路径列表

        Returns:
            ER 文件内容字符串
        """
        function_nodes = []
        parameter_nodes = []
        relationships = []

        func_id = 0
        param_id = 0
        param_name_to_id = {}

        for extracted_data, file_path in zip(extracted_data_list, file_paths):
            # 计算相对路径和模块路径
            relative_path = os.path.relpath(file_path, self.config['project_root'])
            module_path = relative_path.replace(os.sep, '.').replace('.py', '')

            for func_data in extracted_data.get('functions', []):
                func_name = func_data['function_name']
                description = func_data['description']

                # 生成函数节点
                func_id += 1
                func_node_id = f"Preset_Function_{func_id:05d}"

                func_node = (
                    f"Node(ID='{func_node_id}', labels=['函数'], "
                    f"name='{func_name}', 算子模块='{module_path}', "
                    f"算子文件路径='{relative_path}', 详细描述='{description}')"
                )
                function_nodes.append(func_node)

                # 处理输入参数
                for param in func_data.get('input_parameters', []):
                    param_name_code = param['param_name_code']
                    param_desc = param['param_description']
                    param_unit = param.get('param_unit', '')
                    param_default = param.get('param_default_value')

                    # 检查参数是否已存在
                    if param_name_code not in param_name_to_id:
                        param_id += 1
                        param_node_id = f"Preset_Parameter_{param_id:05d}"
                        param_name_to_id[param_name_code] = param_node_id

                        # ============ 修改2: 去掉Merge标签 ============
                        # 生成参数节点（只有'参数'标签，没有Merge标签）
                        param_node = (
                            f"Node(ID='{param_node_id}', labels=['参数'], "
                            f"name='{param_name_code}', name_in_code='{param_name_code}', "
                            f"参数描述='{param_desc}', 参数单位='{param_unit}'"
                        )

                        if param_default is not None:
                            param_node += f", 参数默认值='{param_default}'"

                        param_node += ")"
                        parameter_nodes.append(param_node)

                    # 生成关系
                    rel = f"Relationship('函数', '{func_name}', '输入', '参数', '{param_name_code}')"
                    relationships.append(rel)

                # 处理输出参数
                for param in func_data.get('output_parameters', []):
                    param_name_code = param.get('param_name_code', '')
                    param_desc = param['param_description']
                    param_unit = param.get('param_unit', '')

                    # 检查参数是否已存在
                    if param_name_code not in param_name_to_id:
                        param_id += 1
                        param_node_id = f"Preset_Parameter_{param_id:05d}"
                        param_name_to_id[param_name_code] = param_node_id

                        # ============ 修改2: 去掉Merge标签 ============
                        # 生成参数节点（只有'参数'标签，没有Merge标签）
                        param_node = (
                            f"Node(ID='{param_node_id}', labels=['参数'], "
                            f"name='{param_name_code}', name_in_code='{param_name_code}', "
                            f"参数描述='{param_desc}', 参数单位='{param_unit}')"
                        )
                        parameter_nodes.append(param_node)

                    # 生成关系
                    rel = f"Relationship('参数', '{param_name_code}', '来自', '函数', '{func_name}')"
                    relationships.append(rel)

        # 组装 ER 文件内容
        content = "# ========== 算子函数节点 ==========\n"
        for node in function_nodes:
            content += node + "\n"

        content += "\n# ========== 算子参数节点 ==========\n"
        for node in parameter_nodes:
            content += node + "\n"

        content += "\n# ========== 函数与参数关系 ==========\n"
        for rel in relationships:
            content += rel + "\n"

        return content

    def save_er_file(self, content, filename):
        """保存 ER 文件"""
        output_path = os.path.join(self.output_dir, filename)
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(content)
        return output_path


class OperatorMerger:
    """算子参数融合与入库器"""

    def __init__(self, config):
        """初始化融合器"""
        self.config = config

        # 初始化管理器
        self.neo4j = Neo4jManager(
            uri=config['neo4j_uri'],
            database=config['neo4j_database'],
            user=config['neo4j_user'],
            password=config['neo4j_password']
        )

        self.embedding_manager = EmbeddingManager(config['dashscope_api_key'])
        self.er_parser = ERParser()

    def get_max_ids(self):
        """从数据库查询最大的函数 ID 和参数 ID"""
        # 查询最大函数 ID
        func_query = """
        MATCH (n:函数)
        WHERE n.ID STARTS WITH 'Preset_Function_'
        RETURN n.ID AS id
        ORDER BY n.ID DESC
        LIMIT 1
        """

        func_result = self.neo4j.execute_query(func_query)
        max_func_id = 0

        if func_result:
            func_id_str = func_result[0]['id']
            match = re.search(r'Preset_Function_(\d+)', func_id_str)
            if match:
                max_func_id = int(match.group(1))

        # 查询最大参数 ID
        param_query = """
        MATCH (n:参数)
        WHERE n.ID STARTS WITH 'Preset_Parameter_'
        RETURN n.ID AS id
        ORDER BY n.ID DESC
        LIMIT 1
        """

        param_result = self.neo4j.execute_query(param_query)
        max_param_id = 0

        if param_result:
            param_id_str = param_result[0]['id']
            match = re.search(r'Preset_Parameter_(\d+)', param_id_str)
            if match:
                max_param_id = int(match.group(1))

        return max_func_id, max_param_id

    def update_er_ids(self, er_path, max_func_id, max_param_id):
        """
        更新 ER 文件中的 ID，从最大 ID 开始递增

        Returns:
            更新后的 ER 文件路径
        """
        with open(er_path, 'r', encoding='utf-8') as f:
            content = f.read()

        # ID 映射
        func_id_mapping = {}
        param_id_mapping = {}

        current_func_id = max_func_id
        current_param_id = max_param_id

        # 提取所有函数 ID
        func_pattern = r"ID='(Preset_Function_\d+)'"
        for match in re.finditer(func_pattern, content):
            old_id = match.group(1)
            if old_id not in func_id_mapping:
                current_func_id += 1
                new_id = f"Preset_Function_{current_func_id:05d}"
                func_id_mapping[old_id] = new_id

        # 提取所有参数 ID
        param_pattern = r"ID='(Preset_Parameter_\d+)'"
        for match in re.finditer(param_pattern, content):
            old_id = match.group(1)
            if old_id not in param_id_mapping:
                current_param_id += 1
                new_id = f"Preset_Parameter_{current_param_id:05d}"
                param_id_mapping[old_id] = new_id

        # 替换所有 ID
        for old_id, new_id in func_id_mapping.items():
            content = content.replace(f"ID='{old_id}'", f"ID='{new_id}'")

        for old_id, new_id in param_id_mapping.items():
            content = content.replace(f"ID='{old_id}'", f"ID='{new_id}'")

        # 保存更新后的文件
        updated_path = er_path.replace('.txt', '_updated.txt')
        with open(updated_path, 'w', encoding='utf-8') as f:
            f.write(content)

        print(f"✓ ID 更新完成：函数 {max_func_id} -> {current_func_id}, 参数 {max_param_id} -> {current_param_id}")

        return updated_path

    # ============ 修改3: 新增检查是否第一次执行的方法 ============
    def is_first_execution(self):
        """
        检查是否是第一次执行
        判断标准：数据库中是否存在参数节点

        Returns:
            bool: True表示第一次执行(数据库中没有参数节点)，False表示非第一次
        """
        query = """
        MATCH (p:参数)
        RETURN count(p) AS count
        """
        result = self.neo4j.execute_query(query)
        param_count = result[0]['count'] if result else 0

        is_first = (param_count == 0)
        if is_first:
            print("  ✓ 检测到数据库中没有参数节点，这是第一次执行")
        else:
            print(f"  ✓ 检测到数据库中已有 {param_count} 个参数节点，这是后续执行")

        return is_first

    def import_and_merge(self, er_path):
        """
        导入 ER 文件并进行参数融合

        Args:
            er_path: ER 文件路径
        """
        print("\n" + "=" * 60)
        print("开始导入并融合参数")
        print("=" * 60)

        # ============ 修改4: 判断是否第一次执行 ============
        is_first = self.is_first_execution()

        # 解析 ER 文件
        parser = ERParser()
        nodes, edges = parser.parse_file(er_path)

        print(f"✓ 解析成功：{len(nodes)} 个节点, {len(edges)} 个关系")

        # 创建节点
        print("\n步骤1: 创建节点...")
        created_nodes = {}

        for node_def in nodes:
            node_id = node_def['ID']

            # 合并属性
            properties = {
                'ID': node_def['ID'],
                'name': node_def['name']
            }

            if 'properties' in node_def:
                properties.update(node_def['properties'])

            # 仅为参数节点生成 embedding
            labels = node_def.get('labels', ['Preset'])
            if '参数' in labels:
                name_text = properties.get('name', '')
                param_meaning = properties.get('参数描述', '')
                embedding_text = f"{name_text} {param_meaning}".strip()

                if name_text.strip():
                    print(f"  正在为参数 '{name_text}' 生成 embedding...")
                    embedding = self.embedding_manager.generate_embedding(embedding_text)
                    if embedding:
                        properties['embedding'] = embedding

            # 创建节点
            node = self.neo4j.create_node(labels, properties)
            created_nodes[node_id] = node
            print(f"  ✓ 创建节点: {labels} - {properties.get('name', node_id)}")

        # ============ 修改5: 根据是否第一次执行，选择不同的融合策略 ============
        # 参数融合
        print("\n步骤2: 参数融合...")
        if is_first:
            # 第一次执行：新参数之间互相融合
            param_merge_mapping = self._merge_new_parameters_among_themselves(
                created_nodes
            )
        else:
            # 非第一次执行：新参数与数据库中已有参数融合
            param_merge_mapping = self._merge_with_existing_parameters(
                created_nodes
            )

        # 更新 created_nodes 映射
        # for old_id, new_id in param_merge_mapping.items():
        #     if old_id in created_nodes:
        #         created_nodes[old_id] = created_nodes[new_id]
        for old_id, new_id in param_merge_mapping.items():
            if old_id in created_nodes:
                if new_id in created_nodes:
                    # 目标是新节点，直接用
                    created_nodes[old_id] = created_nodes[new_id]
                else:
                    # 目标是数据库老节点，去库里取
                    existing_node = self.neo4j.get_node_by_id(new_id)
                    if existing_node:
                        created_nodes[old_id] = existing_node
                        created_nodes[new_id] = existing_node

        # 创建关系
        print("\n步骤3: 创建关系...")
        created_relations = 0

        for edge_def in edges:
            start_id = edge_def['start_id']
            end_id = edge_def['end_id']
            rel_type = edge_def['type']

            # 应用参数融合映射
            start_id = param_merge_mapping.get(start_id, start_id)
            end_id = param_merge_mapping.get(end_id, end_id)

            start_node = created_nodes.get(start_id)
            end_node = created_nodes.get(end_id)

            if not start_node or not end_node:
                print(f"  警告: 节点不存在，跳过关系: {start_id} -[{rel_type}]-> {end_id}")
                continue

            # 检查关系是否已存在
            if self.neo4j.relationship_exists(start_node, end_node, rel_type):
                print(f"  关系已存在: {start_id} -[{rel_type}]-> {end_id}")
                continue

            # 创建关系
            self.neo4j.create_relationship(start_node, end_node, rel_type)
            created_relations += 1
            print(f"  ✓ 创建关系: {start_id} -[{rel_type}]-> {end_id}")

        # 更新向量索引
        print("\n步骤4: 更新向量索引...")
        self._update_vector_index()

        # 统计
        print("\n" + "=" * 60)
        print("导入完成！")
        print(f"节点数: {len(created_nodes)}")
        print(f"关系数: {created_relations}")
        print(f"参数融合数: {len(param_merge_mapping)}")
        print("=" * 60)

    # ============ 修改6: 新增第一次执行的融合逻辑 ============
    def _merge_new_parameters_among_themselves(self, new_nodes):
        """
        第一次执行：新参数之间互相融合

        Args:
            new_nodes: 新创建的节点字典

        Returns:
            参数映射字典 {被舍弃的参数ID: 保留的参数ID}
        """
        print("  第一次执行：新参数之间进行融合...")

        # 筛选新参数节点
        new_param_nodes = {}
        for node_id, node in new_nodes.items():
            labels = []
            if hasattr(node, 'labels') and node.labels:
                if isinstance(list(node.labels)[0], str):
                    labels = list(node.labels)
                else:
                    labels = [label.name for label in node.labels]

            if '参数' in labels and 'embedding' in node:
                new_param_nodes[node_id] = node

        if not new_param_nodes:
            print("  新节点中没有参数，跳过融合")
            return {}

        print(f"  找到 {len(new_param_nodes)} 个新参数节点")

        # 参数融合映射（仅精确名字匹配）
        merge_mapping = {}

        # 按 name 分组，同名节点保留第一个，舍弃其余
        name_to_keep_id = {}
        for param_id, node in new_param_nodes.items():
            name = node.get('name', '')
            if name not in name_to_keep_id:
                name_to_keep_id[name] = param_id
            else:
                keep_id = name_to_keep_id[name]
                node_keep = new_param_nodes[keep_id]
                print(f"  发现同名参数: {name}")
                print(f"    保留: {keep_id}")
                print(f"    舍弃: {param_id}")

                # 合并 name_in_code
                self._merge_name_in_code_between_new_nodes(node_keep, node)

                # 记录映射关系
                merge_mapping[param_id] = keep_id

                # 删除被舍弃的节点
                self.neo4j.delete_node_by_id(param_id)

        if merge_mapping:
            print(f"  ✓ 参数融合完成，合并了 {len(merge_mapping)} 个重复参数")
        else:
            print(f"  未发现需要合并的相似参数")

        return merge_mapping

    # ============ 修改7: 修改后续执行的融合逻辑，去掉双语判断 ============
    def _merge_with_existing_parameters(self, new_nodes):
        """
        非第一次执行：将新参数与数据库中已存在的参数进行融合

        Args:
            new_nodes: 新创建的节点字典

        Returns:
            参数映射字典 {new_param_id: existing_param_id}
        """
        print("  后续执行：新参数与数据库已有参数进行融合...")

        # 获取所有已存在的参数节点
        existing_params_query = """
        MATCH (p:参数)
        WHERE p.embedding IS NOT NULL AND NOT p.ID IN $new_ids
        RETURN p.ID AS id, p.name AS name, p.embedding AS embedding
        """
        new_ids = list(new_nodes.keys())
        existing_params = self.neo4j.execute_query(existing_params_query, {"new_ids": new_ids})
        # existing_params_query = """
        # MATCH (p:参数)
        # WHERE p.embedding IS NOT NULL
        # RETURN p.ID AS id, p.name AS name, p.embedding AS embedding
        # """
        #
        # existing_params = self.neo4j.execute_query(existing_params_query)

        if not existing_params:
            print("  数据库中没有已存在的参数，跳过融合")
            return {}

        print(f"  找到 {len(existing_params)} 个已存在的参数节点")

        # 筛选新参数节点
        new_param_nodes = {}
        for node_id, node in new_nodes.items():
            labels = []
            if hasattr(node, 'labels') and node.labels:
                if isinstance(list(node.labels)[0], str):
                    labels = list(node.labels)
                else:
                    labels = [label.name for label in node.labels]

            if '参数' in labels and 'embedding' in node:
                new_param_nodes[node_id] = node

        if not new_param_nodes:
            print("  新节点中没有参数，跳过融合")
            return {}

        print(f"  找到 {len(new_param_nodes)} 个新参数节点")

        # 参数融合映射（仅精确名字匹配）
        merge_mapping = {}
        for new_id, new_node in new_param_nodes.items():
            new_name = new_node.get('name', '')

            exact_match = next((p for p in existing_params if p['name'] == new_name), None)
            if exact_match:
                existing_id = exact_match['id']
                print(f"  发现同名参数: {new_name} -> 映射到 {existing_id}")
                self._merge_name_in_code(new_node, existing_id)
                merge_mapping[new_id] = existing_id
                self.neo4j.delete_node_by_id(new_id)

        if merge_mapping:
            print(f"  ✓ 参数融合完成，合并了 {len(merge_mapping)} 个重复参数")
        else:
            print(f"  未发现需要合并的相似参数")

        return merge_mapping

    def _merge_name_in_code_between_new_nodes(self, node_keep, node_discard):
        """合并两个新节点之间的 name_in_code"""
        name_in_code_keep = node_keep.get('name_in_code')
        name_in_code_discard = node_discard.get('name_in_code')

        all_code_names = []

        # 处理保留节点
        if name_in_code_keep:
            if isinstance(name_in_code_keep, list):
                all_code_names.extend(name_in_code_keep)
            else:
                all_code_names.append(name_in_code_keep)

        # 处理被舍弃节点
        if name_in_code_discard:
            if isinstance(name_in_code_discard, list):
                for name in name_in_code_discard:
                    if name not in all_code_names:
                        all_code_names.append(name)
            else:
                if name_in_code_discard not in all_code_names:
                    all_code_names.append(name_in_code_discard)

        # 更新保留节点
        if all_code_names:
            node_keep['name_in_code'] = all_code_names
            self.neo4j.graph.push(node_keep)

    def _merge_name_in_code(self, new_node, existing_id):
        """合并 name_in_code 到已存在的节点"""
        # 获取已存在节点
        existing_node = self.neo4j.get_node_by_id(existing_id)

        if not existing_node:
            return

        name_in_code_new = new_node.get('name_in_code')
        name_in_code_existing = existing_node.get('name_in_code')

        all_code_names = []

        # 处理已存在节点
        if name_in_code_existing:
            if isinstance(name_in_code_existing, list):
                all_code_names.extend(name_in_code_existing)
            else:
                all_code_names.append(name_in_code_existing)

        # 处理新节点
        if name_in_code_new:
            if isinstance(name_in_code_new, list):
                for name in name_in_code_new:
                    if name not in all_code_names:
                        all_code_names.append(name)
            else:
                if name_in_code_new not in all_code_names:
                    all_code_names.append(name_in_code_new)

        # 更新已存在节点
        if all_code_names:
            existing_node['name_in_code'] = all_code_names
            self.neo4j.graph.push(existing_node)

    def _update_vector_index(self):
        """更新向量索引（如果不存在则创建）"""
        index_name = "presetEntityIndex"

        # 检查索引是否存在
        check_query = "SHOW INDEXES"
        result = self.neo4j.execute_query(check_query)

        index_exists = any(
            idx.get('name') == index_name
            for idx in result
        )

        if not index_exists:
            print(f"  向量索引不存在，创建新索引: {index_name}")
            try:
                self.neo4j.create_vector_index(
                    index_name=index_name,
                    label='Preset',
                    property_name='embedding',
                    dimension=1024,
                    similarity='cosine'
                )
                print(f"  ✓ 创建向量索引: {index_name}")
            except Exception as e:
                print(f"  警告: 向量索引创建失败 - {e}")
        else:
            print(f"  向量索引已存在: {index_name}")


def main():
    # target_file = "calc_Annual_Electricity_Generation_Based_on_Installed_Capacity.py"
    target_file = None

    print("=" * 60)
    print("算子代码抽取与融合入库程序")
    print("=" * 60)

    # 加载配置
    config = get_config()

    # 第一阶段：代码提取
    print("\n" + "=" * 60)
    print("第一阶段：代码信息提取")
    print("=" * 60)

    extractor = OperatorExtractor(config)

    # 扫描文件
    files = extractor.scan_files(target_file)

    if not files:
        print("\n❌ 没有找到符合条件的文件")
        return

    print(f"\n找到 {len(files)} 个文件待处理")

    # 提取信息
    extracted_data_list = []
    valid_files = []

    for file_path in files:
        print(f"\n处理文件: {file_path.name}")

        # 检查装饰器
        if not extractor.check_has_register_operator(file_path):
            print(f"  ⏭️  跳过（无 @register_operator）")
            continue

        print(f"  ✓ 包含 @register_operator，开始提取...")

        # 提取信息
        extracted_data = extractor.extract_from_file(file_path)

        if not extracted_data:
            print(f"  ❌ 提取失败")
            continue

        print(f"  ✓ 提取成功，找到 {len(extracted_data.get('functions', []))} 个函数")

        extracted_data_list.append(extracted_data)
        valid_files.append(file_path)

    if not extracted_data_list:
        print("\n❌ 没有成功提取任何信息")
        return

    # 生成 ER 文件
    print(f"\n生成 ER 文件...")
    er_content = extractor.generate_er_content(extracted_data_list, valid_files)

    # 确定文件名
    if target_file:
        filename = f"operator_ER_{Path(target_file).stem}.txt"
    else:
        filename = "operator_ER_all.txt"

    er_file_path = extractor.save_er_file(er_content, filename)

    # 第二阶段：参数融合与入库
    print("\n" + "=" * 60)
    print("第二阶段：参数融合与入库")
    print("=" * 60)

    merger = OperatorMerger(config)
    max_func_id, max_param_id = merger.get_max_ids()
    print(f"✓ 数据库最大 ID: 函数={max_func_id}, 参数={max_param_id}")
    updated_er_path = merger.update_er_ids(er_file_path, max_func_id, max_param_id)
    merger.import_and_merge(updated_er_path)


if __name__ == '__main__':
    main()