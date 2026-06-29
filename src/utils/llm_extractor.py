# src/utils/llm_extractor.py
import os
from openai import OpenAI


class LLMExtractor:
    """LLM提取器封装类"""

    # ============ 修改点 2: 修改 __init__ 方法 ============
    def __init__(self, config):
        """初始化LLM提取器"""


        api_key = config.get('dashscope_api_key', '')
        model_name = config.get('extraction_model', 'qwen-turbo')
        temperature = config.get('extraction_temperature', 0.1)
        max_tokens = config.get('extraction_max_tokens', 2000)


        print(f"[DEBUG] Model: {model_name}")


        try:
            self.client = OpenAI(
                api_key=api_key,
                base_url="https://dashscope.aliyuncs.com/compatible-mode/v1"
            )
            self.model = model_name
            self.temperature = temperature
            self.max_tokens = max_tokens


        except Exception as e:
            print(f"[ERROR] ❌ DeepSeek 客户端初始化失败: {e}")
            import traceback
            traceback.print_exc()
            raise

        self.prompts_dir = config.get('prompts_dir', '')

    def extract_entities_and_relations(self, text, extraction_type):
        """提取实体和关系"""
        try:
            print(f"[DEBUG] 开始提取 - 类型: {extraction_type}")


            # 加载模板
            template = self._load_template(extraction_type)

            # 构建完整提示词
            full_prompt = template.replace("{text}", text)

            # 执行提取
            completion = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {'role': 'system', 'content': 'You are a helpful assistant.'},
                    {'role': 'user', 'content': full_prompt}
                ],
                temperature=self.temperature,
                max_tokens=self.max_tokens,
                stream=False
            )

            result = completion.choices[0].message.content

            return result

        except Exception as e:
            print(f"\n[ERROR] {'=' * 60}")
            print(f"[ERROR] ❌ 提取过程出错!")
            print(f"[ERROR] 错误类型: {type(e).__name__}")
            print(f"[ERROR] 错误信息: {str(e)}")
            print(f"[ERROR] {'=' * 60}\n")
            import traceback
            traceback.print_exc()
            raise
    # ============ 修改点 3 结束 ============

    def _load_template(self, extraction_type):
        """加载本体提示模板"""
        if extraction_type == 'conclusion':
            template_file = 'ontologyAndPrompt_CE.txt'
        elif extraction_type == 'method':
            template_file = 'ontologyAndPrompt_ME.txt'
        else:
            raise ValueError(f"未知的提取类型: {extraction_type}")

        template_path = os.path.join(self.prompts_dir, template_file)

        if not os.path.exists(template_path):
            raise FileNotFoundError(
                f"模板文件不存在: {template_path}\n"
                f"请将模板文件放在 prompts/ 目录下"
            )

        with open(template_path, 'r', encoding='utf-8') as f:
            return f.read()


class EntityValidator:
    """实体和关系质检器"""

    def validate_and_fix(self, result, base_timestamp):
        """完整的质检流程"""
        print("\n[INFO] 检查是否有不同类型的实体重名...")
        result = self._check_and_resolve_duplicate_names(result)

        print("\n[INFO] 检查并删除孤立节点...")
        result = self._remove_isolated_nodes(result)

        print("\n[INFO] 检查节点完整性...")
        result = self._validate_and_fix_nodes(result, base_timestamp)

        return result
    def _validate_and_fix_nodes(self, result, base_timestamp, max_retries=3):
        """验证并修复节点完整性，确保所有关系中的节点都有定义"""
        import re
        import random

        for attempt in range(1, max_retries + 1):
            print(f"[INFO] 第{attempt}次检查...")

            # 解析现有节点
            existing_nodes = self._parse_existing_nodes(result)

            # 解析关系中需要的节点
            required_nodes = self._parse_relationship_nodes(result)

            # 找出缺失的节点
            missing = required_nodes - existing_nodes

            if not missing:
                print(f"[INFO] ✅ 节点完整性检查通过，无缺失")
                return result

            print(f"[INFO] ⚠️ 发现 {len(missing)} 个缺失节点，正在自动补充...")
            for labels, name in missing:
                print(f"       - [{labels}] {name}")

            # 补充缺失节点
            result = self._add_missing_nodes(result, missing, base_timestamp)

        print(f"[WARNING] ⚠️ 达到最大重试次数({max_retries})")
        return result

    def _parse_existing_nodes(self, result):
        """解析已存在的节点，返回 (labels, name) 集合"""
        import re
        nodes = set()

        # 匹配单个标签形式: labels='流程'
        pattern1 = r"Node\(ID='[^']+',labels='([^']+)',name='([^']+)'"
        for match in re.finditer(pattern1, result):
            labels = match.group(1)
            name = match.group(2)
            nodes.add((labels, name))

        # 匹配列表标签形式: labels=['流程','技术']，只取第一个标签
        pattern2 = r"Node\(ID='[^']+',labels=\['([^']+)'[^\]]*\],name='([^']+)'"
        for match in re.finditer(pattern2, result):
            first_label = match.group(1)  # 只取列表中的第一个标签
            name = match.group(2)
            nodes.add((first_label, name))

        return nodes

    def _parse_relationship_nodes(self, result):
        """解析关系中涉及的所有节点，返回 (labels, name) 集合"""
        import re
        nodes = set()
        pattern = r"Relationship\('([^']+)','([^']+)','[^']+','([^']+)','([^']+)'\)"

        for match in re.finditer(pattern, result):
            # 起始节点
            start_label = match.group(1)
            start_name = match.group(2)
            nodes.add((start_label, start_name))

            # 结束节点
            end_label = match.group(3)
            end_name = match.group(4)
            nodes.add((end_label, end_name))

        return nodes

    def _add_missing_nodes(self, result, missing_nodes, base_timestamp):
        """添加缺失的节点定义"""
        import random

        lines = result.split('\n')

        # 找到最后一个Node行的位置
        last_node_idx = -1
        for i, line in enumerate(lines):
            if line.strip().startswith('Node('):
                last_node_idx = i

        # 类型映射（根据您的示例）
        label_to_prefix = {
            '论文': 'Paper',
            '方法': 'Method',
            '流程': 'Process',
            '通用模型': 'GeneralModel',
            '光伏模型': 'PVModel',
            '通用工具': 'GeneralTool',
            '光伏工具': 'PVTool',
            '数据': 'Data',
        }

        # 生成缺失节点的定义
        new_nodes = []
        for labels, name in missing_nodes:
            prefix = label_to_prefix.get(labels, 'Unknown')
            random_suffix = str(random.randint(10000, 99999))
            node_id = f"{prefix}_{base_timestamp}_{random_suffix}"

            node_def = f"Node(ID='{node_id}',labels='{labels}',name='{name}')"
            new_nodes.append(node_def)

        # 插入到最后一个Node之后
        if last_node_idx >= 0:
            lines = lines[:last_node_idx + 1] + new_nodes + lines[last_node_idx + 1:]
        else:
            # 如果没有Node，插入到开头
            lines = new_nodes + lines

        return '\n'.join(lines)

    def _check_and_resolve_duplicate_names(self, result):
        """检查并解决不同类型实体的重名问题"""
        import re

        # 查找重名节点
        duplicates = self._find_duplicate_names(result)

        if not duplicates:
            print("[INFO] ✅ 无重名节点")
            return result

        # 显示重名并获取用户选择
        nodes_to_remove = self._ask_user_choice(duplicates)

        # 删除未选中的节点及其相关关系
        result = self._remove_nodes_and_relations(result, nodes_to_remove)

        return result

    def _find_duplicate_names(self, result):
        """查找不同类型但同名的节点"""
        import re

        nodes_by_name = {}

        # 匹配单标签节点
        pattern1 = r"Node\(ID='([^']+)',labels='([^']+)',name='([^']+)'[^\)]*\)"
        for match in re.finditer(pattern1, result):
            node_id = match.group(1)
            labels = match.group(2)
            name = match.group(3)

            if name not in nodes_by_name:
                nodes_by_name[name] = []
            nodes_by_name[name].append({
                'id': node_id,
                'labels': labels,
                'name': name,
                'full_match': match.group(0)
            })

        # 匹配双标签节点（流程类）
        pattern2 = r"Node\(ID='([^']+)',labels=\['([^']+)'[^\]]*\],name='([^']+)'[^\)]*\)"
        for match in re.finditer(pattern2, result):
            node_id = match.group(1)
            first_label = match.group(2)
            name = match.group(3)

            if name not in nodes_by_name:
                nodes_by_name[name] = []
            nodes_by_name[name].append({
                'id': node_id,
                'labels': first_label,  # 只取第一个标签
                'name': name,
                'full_match': match.group(0)
            })

        # 筛选出重名的节点（不同labels，相同name）
        duplicates = {}
        for name, nodes in nodes_by_name.items():
            if len(nodes) > 1:
                # 检查是否真的是不同类型
                labels_set = set(node['labels'] for node in nodes)
                if len(labels_set) > 1:
                    duplicates[name] = nodes

        return duplicates

    def _ask_user_choice(self, duplicates):
        """询问用户选择保留哪个节点"""
        nodes_to_remove = []

        print(f"\n[WARNING] ⚠️ 发现 {len(duplicates)} 组重名节点（不同类型）\n")

        for name, nodes in duplicates.items():
            print(f"{'=' * 60}")
            print(f"节点名称: '{name}'")
            print(f"发现 {len(nodes)} 个不同类型的节点:\n")

            for idx, node in enumerate(nodes, 1):
                print(f"  [{idx}] 类型: {node['labels']}")
                print(f"      ID: {node['id']}\n")

            # 获取用户选择
            while True:
                choice = input(f"请选择保留哪一个？输入序号 (1-{len(nodes)}): ").strip()
                try:
                    choice_idx = int(choice) - 1
                    if 0 <= choice_idx < len(nodes):
                        break
                    else:
                        print(f"[ERROR] 请输入 1 到 {len(nodes)} 之间的数字")
                except ValueError:
                    print("[ERROR] 请输入有效的数字")

            # 记录要删除的节点
            for idx, node in enumerate(nodes):
                if idx != choice_idx:
                    nodes_to_remove.append(node)

            print(f"[INFO] ✅ 已选择保留: [{choice_idx + 1}] {nodes[choice_idx]['labels']} - {name}\n")

        return nodes_to_remove

    def _remove_nodes_and_relations(self, result, nodes_to_remove):
        """删除指定的节点及其相关的关系"""
        import re

        if not nodes_to_remove:
            return result

        lines = result.split('\n')

        # 收集要删除的节点的 (labels, name)
        nodes_info = [(node['labels'], node['name']) for node in nodes_to_remove]

        print(f"[INFO] 正在删除 {len(nodes_to_remove)} 个节点及其相关关系...\n")

        new_lines = []
        removed_nodes_count = 0
        removed_relations_count = 0

        for line in lines:
            should_remove = False

            # 检查是否是要删除的Node行
            for node in nodes_to_remove:
                if node['full_match'] in line:
                    should_remove = True
                    removed_nodes_count += 1
                    print(f"  - 删除节点: [{node['labels']}] {node['name']}")
                    break

            # 检查是否是涉及这些节点的Relationship行
            if not should_remove and line.strip().startswith('Relationship('):
                for labels, name in nodes_info:
                    # 检查关系中是否包含该节点
                    pattern = rf"Relationship\('[^']*','[^']*','[^']*','{re.escape(labels)}','{re.escape(name)}'\)"
                    if re.search(pattern, line):
                        should_remove = True
                        removed_relations_count += 1
                        break

                    pattern = rf"Relationship\('{re.escape(labels)}','{re.escape(name)}','[^']*','[^']*','[^']*'\)"
                    if re.search(pattern, line):
                        should_remove = True
                        removed_relations_count += 1
                        break

            if not should_remove:
                new_lines.append(line)

        print(f"\n[INFO] ✅ 共删除 {removed_nodes_count} 个节点，{removed_relations_count} 条关系\n")

        return '\n'.join(new_lines)

    def _remove_isolated_nodes(self, result):
        """删除孤立节点（在关系中不存在的节点）"""
        import re

        # 解析所有节点
        all_nodes = self._parse_all_nodes_with_details(result)

        # 解析关系中使用的节点
        nodes_in_relationships = self._parse_nodes_in_relationships(result)

        # 找出孤立节点（存在于节点列表但不在关系中）
        isolated_nodes = []
        for node in all_nodes:
            node_key = (node['labels'], node['name'])
            if node_key not in nodes_in_relationships:
                isolated_nodes.append(node)

        if not isolated_nodes:
            print("[INFO] ✅ 无孤立节点")
            return result

        print(f"[WARNING] ⚠️ 发现 {len(isolated_nodes)} 个孤立节点，正在删除...")

        # 删除孤立节点
        lines = result.split('\n')
        new_lines = []
        removed_count = 0

        for line in lines:
            should_remove = False

            # 检查是否是孤立节点
            for node in isolated_nodes:
                if node['full_match'] in line:
                    should_remove = True
                    removed_count += 1
                    print(f"  - 删除孤立节点: [{node['labels']}] {node['name']}")
                    break

            if not should_remove:
                new_lines.append(line)

        print(f"[INFO] ✅ 共删除 {removed_count} 个孤立节点\n")

        return '\n'.join(new_lines)

    def _parse_all_nodes_with_details(self, result):
        """解析所有节点的详细信息"""
        import re

        nodes = []

        # 匹配单标签节点
        pattern1 = r"Node\(ID='([^']+)',labels='([^']+)',name='([^']+)'[^\)]*\)"
        for match in re.finditer(pattern1, result):
            nodes.append({
                'id': match.group(1),
                'labels': match.group(2),
                'name': match.group(3),
                'full_match': match.group(0)
            })

        # 匹配列表标签节点，只取第一个标签
        pattern2 = r"Node\(ID='([^']+)',labels=\['([^']+)'[^\]]*\],name='([^']+)'[^\)]*\)"
        for match in re.finditer(pattern2, result):
            nodes.append({
                'id': match.group(1),
                'labels': match.group(2),  # 只取第一个标签
                'name': match.group(3),
                'full_match': match.group(0)
            })

        return nodes

    def _parse_nodes_in_relationships(self, result):
        """解析关系中使用的所有节点，返回 (labels, name) 集合"""
        import re

        nodes = set()
        pattern = r"Relationship\('([^']+)','([^']+)','[^']+','([^']+)','([^']+)'\)"

        for match in re.finditer(pattern, result):
            # 起始节点
            start_label = match.group(1)
            start_name = match.group(2)
            nodes.add((start_label, start_name))

            # 结束节点
            end_label = match.group(3)
            end_name = match.group(4)
            nodes.add((end_label, end_name))

        return nodes
