# src/utils/er_parser.py
import re
from typing import List, Dict, Tuple


class ERParser:
    """实体关系文件解析器"""

    @staticmethod
    def parse_file(file_path: str) -> Tuple[List[Dict], List[Dict]]:
        """
        解析ER文件，提取节点和关系

        Args:
            file_path: ER文件路径

        Returns:
            (nodes, edges) 元组
        """
        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read()

        nodes = ERParser._parse_nodes(content)

        # 建立name到ID的映射（关键步骤！）
        name_to_id = {}
        for node in nodes:
            name = node.get('name')
            node_id = node.get('ID')
            if name and node_id:
                name_to_id[name] = node_id

        # 解析关系，传入映射表
        edges = ERParser._parse_edges(content, name_to_id)

        return nodes, edges


    @staticmethod
    def _parse_nodes(content: str) -> List[Dict]:
        """解析节点"""
        nodes = []
        node_contents = ERParser._extract_balanced_content(content, 'Node')

        for node_content in node_contents:
        # nodes = []
        # node_pattern = r"Node\((.*?)\)"
        # node_matches = re.finditer(node_pattern, content, re.DOTALL)
        #
        # for match in node_matches:
        #     node_content = match.group(1)
            node_data = {'properties': {}}

            # 1. 解析labels（支持单标签和多标签）
            labels = []

            # 单标签格式: labels='标签'
            single_label_match = re.search(r"labels='([^']+)'", node_content)
            if single_label_match:
                labels = [single_label_match.group(1)]  # 改为列表
            else:
                # 多标签格式: labels=['标签1','标签2']
                multi_label_match = re.search(r"labels=\[([^\]]+)\]", node_content)
                if multi_label_match:
                    labels_content = multi_label_match.group(1)
                    label_items = re.findall(r"'([^']+)'|\"([^\"]+)\"", labels_content)
                    # 保留所有标签（关键修改！）
                    labels = [item[0] if item[0] else item[1] for item in label_items]

            if labels:
                node_data['labels'] = labels  # 现在是列表

            # 2. 解析ID
            id_match = re.search(r"ID='([^']+)'", node_content)
            if id_match:
                node_data['ID'] = id_match.group(1)

            # 3. 解析name
            name_match = re.search(r"name='([^']+)'", node_content)
            if name_match:
                node_data['name'] = name_match.group(1)

            # 4. 解析其他属性（排除ID、labels、name）
            # 移除labels部分避免干扰
            content_without_labels = re.sub(r"labels='[^']+'", "", node_content)
            content_without_labels = re.sub(r"labels=\[[^\]]+\]", "", content_without_labels)

            # 提取其他属性
            properties = re.findall(r"(\w+)='([^']*)'", content_without_labels)
            for key, value in properties:
                if key not in ['ID', 'labels', 'name']:
                    node_data['properties'][key] = value

            # 5. 验证必需字段
            if 'ID' in node_data and 'labels' in node_data and 'name' in node_data:
                nodes.append(node_data)
            else:
                print(f"警告: 节点缺少必需字段: {node_content[:100]}")
                print(
                    f"  解析结果: ID={node_data.get('ID')}, labels={node_data.get('labels')}, name={node_data.get('name')}")

        return nodes

    @staticmethod
    def _parse_edges(content: str, name_to_id: Dict[str, str]) -> List[Dict]:
        """
        解析关系

        支持两种格式：
        1. Edge(start_id='xxx',end_id='yyy',type='zzz')
        2. Relationship('label1','id_or_name1','rel_type','label2','id_or_name2')

        Args:
            content: 文件内容
            name_to_id: name到ID的映射字典
        """
        edges = []

        # 格式1: Edge格式
        edge_contents = ERParser._extract_balanced_content(content, 'Edge')

        for edge_content in edge_contents:
        # edge_pattern = r"Edge\((.*?)\)"
        # edge_matches = re.finditer(edge_pattern, content)
        #
        # for match in edge_matches:
        #     edge_content = match.group(1)
            attr_pattern = r"(\w+)=(['\"])([^'\"]*)\2"
            attributes = re.findall(attr_pattern, edge_content)

            edge_data = {}
            for key, _, value in attributes:
                edge_data[key] = value

            if 'start_id' in edge_data and 'end_id' in edge_data and 'type' in edge_data:
                edges.append(edge_data)

        # 格式2: Relationship格式
        rel_contents = ERParser._extract_balanced_content(content, 'Relationship')

        for rel_content in rel_contents:
        # rel_pattern = r"Relationship\((.*?)\)"
        # rel_matches = re.finditer(rel_pattern, content)
        #
        # for match in rel_matches:
        #     rel_content = match.group(1)
            # 预处理：替换引号内的特殊字符
            rel_content = ERParser._process_string(rel_content)
            parts = [item.strip(" ").strip("'\"") for item in rel_content.split(",")]

            if len(parts) >= 5:
                # start_identifier = parts[1]
                # end_identifier = parts[4]
                # 还原被替换的符号（关键步骤！）
                start_identifier = parts[1].replace('，', ',').replace('为', '=')
                end_identifier = parts[4].replace('，', ',').replace('为', '=')

                # 尝试将name转换为ID（关键步骤！）
                start_id = name_to_id.get(start_identifier, start_identifier)
                end_id = name_to_id.get(end_identifier, end_identifier)

                edge_data = {
                    'start_id': start_id,
                    'end_id': end_id,
                    'type': parts[2]
                }
                edges.append(edge_data)

        return edges

    @staticmethod
    def _process_string(input_str: str) -> str:
        """预处理字符串，替换引号内的特殊字符"""

        def replace_commas_in_quotes(match):
            return match.group(0).replace(',', '，').replace('=', '为')

        pattern = r"'[^']*'"
        result = re.sub(pattern, replace_commas_in_quotes, input_str)
        return result

    @staticmethod
    def merge_er_results(primary_er, supplementary_er):
        """
        合并两个ER结果，避免重复

        参数:
            primary_er: 主要结果（如Abstract提取的）
            supplementary_er: 补充结果（如Conclusion提取的）

        返回:
            合并后的ER文本
        """
        if not supplementary_er or not supplementary_er.strip():
            return primary_er

        if not primary_er or not primary_er.strip():
            return supplementary_er

        # 提取两个结果中的所有节点和关系
        primary_nodes = ERParser._extract_nodes_text(primary_er)
        supplementary_nodes = ERParser._extract_nodes_text(supplementary_er)

        primary_rels = ERParser._extract_relationships_text(primary_er)
        supplementary_rels = ERParser._extract_relationships_text(supplementary_er)

        # 合并节点（去重并合并属性）
        merged_nodes = ERParser._merge_nodes_list(primary_nodes, supplementary_nodes)

        # 合并关系（去重）
        merged_rels = ERParser._merge_relationships_list(primary_rels, supplementary_rels)

        # 重新组装
        result_lines = []

        # 添加节点
        for node in merged_nodes:
            result_lines.append(node)

        # 添加关系
        for rel in merged_rels:
            result_lines.append(rel)

        return '\n'.join(result_lines)

    @staticmethod
    def _extract_nodes_text(er_text):
        """提取所有节点定义"""
        pattern = r"Node\([^)]+\)"
        return re.findall(pattern, er_text)

    @staticmethod
    def _extract_relationships_text(er_text):
        """提取所有关系定义"""
        pattern = r"Relationship\([^)]+\)"
        return re.findall(pattern, er_text)

    @staticmethod
    def _merge_nodes_list(primary_nodes, supplementary_nodes):
        """
        合并节点，相同name的节点合并属性
        """
        # 将节点转换为字典便于处理
        node_dict = {}

        # 处理主要节点
        for node in primary_nodes:
            name = ERParser._extract_node_name_from_text(node)
            if name:
                node_dict[name] = node

        # 合并补充节点
        for node in supplementary_nodes:
            name = ERParser._extract_node_name_from_text(node)
            if not name:
                continue

            if name in node_dict:
                # 合并属性（避免重复）
                node_dict[name] = ERParser._merge_node_attributes_text(
                    node_dict[name],
                    node
                )
            else:
                node_dict[name] = node

        return list(node_dict.values())

    @staticmethod
    def _extract_node_name_from_text(node_str):
        """从节点字符串中提取name"""
        match = re.search(r"name='([^']+)'", node_str)
        return match.group(1) if match else None

    @staticmethod
    def _merge_node_attributes_text(node1, node2):
        """
        合并两个节点的属性
        策略：保留node1的属性，添加node2中node1没有的属性
        """
        # 提取所有属性
        attrs1 = ERParser._extract_attributes_from_text(node1)
        attrs2 = ERParser._extract_attributes_from_text(node2)

        # 合并
        merged_attrs = attrs1.copy()
        for key, value in attrs2.items():
            if key not in merged_attrs or not merged_attrs[key]:
                merged_attrs[key] = value

        # 重建节点字符串
        labels = re.search(r"labels='([^']+)'", node1)
        labels_str = labels.group(1) if labels else ""

        attr_strs = [f"{k}='{v}'" for k, v in merged_attrs.items()]

        return f"Node(labels='{labels_str}', {', '.join(attr_strs)})"

    @staticmethod
    def _extract_attributes_from_text(node_str):
        """提取节点的所有属性"""
        attrs = {}

        # 匹配所有 key='value' 形式
        pattern = r"(\w+)='([^']*)'"
        matches = re.findall(pattern, node_str)

        for key, value in matches:
            if key != 'labels':  # 排除labels
                attrs[key] = value

        return attrs

    @staticmethod
    def _merge_relationships_list(primary_rels, supplementary_rels):
        """
        合并关系，去重
        """
        # 使用集合去重
        all_rels = set(primary_rels + supplementary_rels)
        return list(all_rels)

    @staticmethod
    def _extract_balanced_content(content: str, keyword: str) -> List[str]:
        """
        使用括号平衡+引号状态提取完整内容

        Args:
            content: 完整文本
            keyword: 关键词，如 'Node', 'Edge', 'Relationship'

        Returns:
            提取到的内容列表（不含外层括号）
        """
        results = []
        search_pattern = keyword + '('
        start_pos = 0

        while True:
            # 找到关键词起始位置
            idx = content.find(search_pattern, start_pos)
            if idx == -1:
                break

            # 从左括号之后开始
            inner_start = idx + len(search_pattern)
            bracket_count = 1
            in_quote = False
            i = inner_start

            while i < len(content) and bracket_count > 0:
                char = content[i]

                # 处理引号状态（忽略转义的引号）
                if char == "'" and (i == 0 or content[i - 1] != '\\'):
                    in_quote = not in_quote

                # 只有在引号外才计算括号
                if not in_quote:
                    if char == '(':
                        bracket_count += 1
                    elif char == ')':
                        bracket_count -= 1

                i += 1

            # 提取内容（不含最后的右括号）
            if bracket_count == 0:
                inner_content = content[inner_start:i - 1]
                results.append(inner_content)

            start_pos = i

        return results