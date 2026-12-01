# src/steps/step4_knowledge_fusion.py
import os
import re
import json
import time
from typing import List, Dict, Tuple
from .base_step import PipelineStep
from src.utils.neo4j_manager import Neo4jManager
from src.utils.embedding_manager import EmbeddingManager
import dashscope
import numpy as np


class KnowledgeFusionStep(PipelineStep):
    """知识融合：Lower → Merge → Preset"""

    def __init__(self):
        # 流程类型到Preset的映射
        self.type_to_preset = {
            '地理': 'Preset_Process_00001',
            '物理': 'Preset_Process_00002',
            '技术': 'Preset_Process_00003',
            '经济': 'Preset_Process_00004',
            '碳减排': 'Preset_Process_00005'
        }

    def execute(self, context: dict, config: dict) -> None:
        """执行知识融合"""
        paper_id = context['paper_id']
        print(f"  开始知识融合: {paper_id}")
        
        try:
            # 初始化管理器
            neo4j = Neo4jManager(
                uri=config['neo4j_uri'],
                database=config['neo4j_database'],
                user=config['neo4j_user'],
                password=config['neo4j_password']
            )
            embedding_mgr = EmbeddingManager(config['dashscope_api_key'])
            dashscope.api_key = config['dashscope_api_key']

            # 步骤1: 获取本论文的所有Lower节点
            print("    步骤1: 获取本论文的Lower节点...")
            lower_nodes = self._get_lower_nodes_by_paper(neo4j, paper_id)
            print(f"      找到 {len(lower_nodes)} 个Lower节点")

            if not lower_nodes:
                print("      无需融合")
                return

            # 步骤2: 按类型分组
            print("    步骤2: 按类型分组...")
            grouped_nodes = self._group_nodes_by_type(lower_nodes)
            for node_type, nodes in grouped_nodes.items():
                print(f"      {node_type}: {len(nodes)} 个节点")

            # 步骤3: 逐类型融合
            print("    步骤3: 执行融合...")
            fusion_mapping = {}  # {lower_id: merge_id}

            # 先处理非区域光伏的节点（区域需要先建好Merge，区域光伏再挂上去）
            non_pv_types = {k: v for k, v in grouped_nodes.items() if k != '区域光伏'}
            pv_types = {k: v for k, v in grouped_nodes.items() if k == '区域光伏'}

            for node_type, nodes in non_pv_types.items():
                print(f"      处理类型: {node_type}")

                # 获取该类型已有的Merge节点
                existing_merges = self._get_existing_merges(neo4j, node_type)
                print(f"        已有 {len(existing_merges)} 个Merge节点")

                # 逐个Lower节点处理
                for lower_node in nodes:
                    merge_id, is_new = self._find_or_create_merge(
                        neo4j, embedding_mgr, dashscope,
                        lower_node, existing_merges, node_type
                    )
                    fusion_mapping[lower_node['ID']] = merge_id

            # 处理区域光伏：每个Lower节点直接复制为一个新Merge节点
            for node_type, nodes in pv_types.items():
                print(f"      处理类型: {node_type}（直接复制模式）")
                for lower_node in nodes:
                    merge_id = self._copy_as_merge(neo4j, lower_node, node_type)
                    fusion_mapping[lower_node['ID']] = merge_id
                    print(f"        + 复制: {lower_node['name']} → {merge_id}")

            # 步骤4: 连接流程类Merge到Preset
            print("    步骤4: 连接流程类Merge到Preset...")
            self._connect_to_preset(neo4j)

            # 步骤5: 传递关系
            print("    步骤5: 传递关系到Merge层...")
            self._inherit_relationships(neo4j, paper_id, fusion_mapping)

            # 步骤6: 重新计算权重
            print("    步骤6: 重新计算所有Merge权重...")
            self._recalculate_all_weights(neo4j)

            # 更新上下文
            context['fusion_count'] = len(fusion_mapping)
            print(f"  融合完成: {len(fusion_mapping)} 个节点")
            
        except Exception as e:
            print(f"  ❌ 知识融合过程出现严重错误: {e}")
            import traceback
            traceback.print_exc()

    def _get_lower_nodes_by_paper(self, neo4j, paper_id: str) -> List[Dict]:
        """获取本论文的所有Lower节点（排除不参与融合的类型）"""
        query = """
        MATCH (n:Lower)
        WHERE n.ID =~ $pattern 
          AND NOT n:方法
          AND NOT n:函数
          AND NOT n:参数
          AND NOT n:算子
        RETURN n.ID AS ID, n.name AS name, labels(n) AS labels, 
               n.embedding AS embedding, properties(n) AS properties
        """
        # ↑ 修改1：移除了 AND NOT n:区域光伏，让区域光伏进入融合流程
        pattern = f".*_{paper_id}_.*"
        result = neo4j.graph.run(query, pattern=pattern).data()
        return result

    def _group_nodes_by_type(self, nodes: List[Dict]) -> Dict[str, List[Dict]]:
        """按类型分组（流程节点需要子类型，其他节点只需要主类型）"""
        grouped = {}

        for node in nodes:
            labels = node['labels']
            main_type, sub_type = self._extract_types_from_labels(labels)

            # 只有流程节点需要子类型，其他节点只用主类型
            if main_type == '流程' and sub_type:
                type_key = f"{main_type}-{sub_type}"
            else:
                type_key = main_type

            if type_key not in grouped:
                grouped[type_key] = []
            grouped[type_key].append(node)

        return grouped

    def _extract_types_from_labels(self, labels: List[str]) -> Tuple[str, str]:
        """从标签中提取主类型和子类型"""
        exclude = {'Lower', 'Preset', 'Upper', 'Merge'}
        valid_labels = [l for l in labels if l not in exclude and not l.startswith('Paper_')]

        # 修改2：区域光伏作为独立类型优先识别（在通用工具/模型判断之前）
        if '区域光伏' in valid_labels:
            return '区域光伏', None

        # 严格识别4种模型/工具类型
        if '光伏模型' in valid_labels:
            return '光伏模型', None
        elif '光伏工具' in valid_labels:
            return '光伏工具', None
        elif '通用模型' in valid_labels:
            return '通用模型', None
        elif '通用工具' in valid_labels:
            return '通用工具', None
        
        # 流程类型需要子类型
        if '流程' in valid_labels:
            sub_types = ['地理', '物理', '技术', '经济', '碳减排']
            for sub_type in sub_types:
                if sub_type in valid_labels:
                    return '流程', sub_type
            return '流程', None
        
        # 其他类型
        main_types = ['数据', '区域', '可利用系数', '论文']
        for mt in main_types:
            if mt in valid_labels:
                return mt, None
        
        # 兜底
        return valid_labels[0] if valid_labels else 'Unknown', None

    def _get_existing_merges(self, neo4j, node_type: str) -> List[Dict]:
        """获取指定类型的所有Merge节点"""
        if node_type.startswith('流程-'):
            main_type, sub_type = node_type.split('-', 1)
            query = f"""
            MATCH (n:Merge:`{main_type}`:`{sub_type}`)
            RETURN elementId(n) AS element_id, n.ID AS ID, n.name AS name,
                   n.source AS source, n.embedding AS embedding,
                   properties(n) AS properties
            """
        else:
            query = f"""
            MATCH (n:Merge:`{node_type}`)
            RETURN elementId(n) AS element_id, n.ID AS ID, n.name AS name,
                   n.source AS source, n.embedding AS embedding,
                   properties(n) AS properties, labels(n) AS labels
            """
        return neo4j.graph.run(query).data()

    def _find_or_create_merge(self, neo4j, embedding_mgr, dashscope_client,
                              lower_node: Dict, existing_merges: List[Dict],
                              node_type: str) -> Tuple[str, bool]:
        """查找或创建Merge节点，返回(Merge的ID, 是否新建)"""
        lower_name = lower_node['name']
        
        # 数据类型特殊处理：去区域化
        if '数据' in node_type:
            lower_name_cleaned = self._remove_region_from_name(lower_name)
        # 区域类型特殊处理：规范化地名
        elif node_type == '区域':
            lower_name_cleaned = self._normalize_region_name(lower_name)
        else:
            lower_name_cleaned = lower_name

        # 遍历已有Merge节点，判断相似性
        for merge_node in existing_merges:
            merge_name = merge_node['name']

            # 快速判断：数据类型去区域后名称相同
            if '数据' in node_type:
                merge_name_cleaned = self._remove_region_from_name(merge_name)
                if lower_name_cleaned == merge_name_cleaned and lower_name_cleaned:
                    print(f"        ✓ 数据融合: {lower_name} → {merge_name}")
                    self._update_merge(neo4j, merge_node, lower_node)
                    return merge_node['ID'], False
            
            # 快速判断：区域类型规范化后名称相同
            elif node_type == '区域':
                merge_name_cleaned = self._normalize_region_name(merge_name)
                if lower_name_cleaned == merge_name_cleaned and lower_name_cleaned:
                    print(f"        ✓ 区域融合: {lower_name} → {merge_name}")
                    self._update_merge(neo4j, merge_node, lower_node)
                    return merge_node['ID'], False

            # 相似性判断（其他类型）
            if self._is_similar(embedding_mgr, dashscope_client,
                                lower_node, merge_node, node_type):
                print(f"        ✓ 融合: {lower_name} → {merge_name}")
                self._update_merge(neo4j, merge_node, lower_node)
                return merge_node['ID'], False

        # 不相似，创建新Merge节点
        merge_id = self._create_new_merge(neo4j, lower_node, node_type)
        print(f"        + 新建Merge: {lower_name}")
        return merge_id, True

    def _copy_as_merge(self, neo4j, lower_node: Dict, node_type: str) -> str:
        """
        修改3：区域光伏专用——每个Lower节点直接复制为一个独立的Merge节点，
        不做去重，source指向自身Lower ID，保持与区域Merge节点的关联可通过
        _inherit_relationships传递。
        """
        merge_id = f"Merge_{node_type}_{int(time.time() * 1000)}"

        properties = lower_node['properties'].copy()
        properties['ID'] = merge_id
        properties['name'] = lower_node['name']
        properties['source'] = [lower_node['ID']]
        # 保留embedding便于后续可能的检索
        if lower_node.get('embedding'):
            properties['embedding'] = lower_node['embedding']

        labels = ['Merge', node_type]  # ['Merge', '区域光伏']
        neo4j.create_node(labels, properties)
        return merge_id

    def _is_similar(self, embedding_mgr, dashscope_client,
                    lower_node: Dict, merge_node: Dict, node_type: str) -> bool:
        """判断两个节点是否相似"""
        if lower_node.get('embedding') and merge_node.get('embedding'):
            similarity = self._cosine_similarity(
                lower_node['embedding'],
                merge_node['embedding']
            )
            if similarity < 0.9:
                return False
            return True
        return False

    def _cosine_similarity(self, vec1, vec2):
        """计算余弦相似度"""
        vec1 = np.array(vec1)
        vec2 = np.array(vec2)
        return np.dot(vec1, vec2) / (np.linalg.norm(vec1) * np.linalg.norm(vec2))

    def _update_merge(self, neo4j, merge_node: Dict, lower_node: Dict):
        """更新已有Merge节点的source和属性"""
        merge_element_id = merge_node['element_id']
        lower_id = lower_node['ID']

        current_source = self._merge_list_property(
            merge_node.get('source'), lower_id
        )

        merged_props = self._merge_properties(
            merge_node['properties'],
            lower_node['properties']
        )

        query = """
        MATCH (n) WHERE elementId(n) = $element_id
        SET n.source = $source
        """
        params = {'element_id': merge_element_id, 'source': current_source}
        
        for key, value in merged_props.items():
            if key not in ['ID', 'name', 'source', 'weight', 'embedding']:
                query += f", n.`{key}` = ${key}"
                params[key] = value

        neo4j.graph.run(query, **params)

    def _merge_list_property(self, current_value, new_value) -> list:
        """合并属性为列表格式"""
        if current_value is None:
            current_list = []
        elif isinstance(current_value, list):
            current_list = current_value.copy()
        else:
            current_list = [current_value] if current_value else []

        if new_value is None:
            new_list = []
        elif isinstance(new_value, list):
            new_list = new_value
        else:
            new_list = [new_value] if new_value else []

        for item in new_list:
            if item and item not in current_list:
                current_list.append(item)

        return current_list

    def _merge_properties(self, merge_props: Dict, lower_props: Dict) -> Dict:
        """合并属性（换行拼接）"""
        merged = merge_props.copy()

        for key, value in lower_props.items():
            if key in ['ID', 'name', 'source', 'weight', 'embedding']:
                continue

            if key in merged and merged[key] != value:
                merged[key] = f"{merged[key]}\n{value}"
            elif key not in merged:
                merged[key] = value

        return merged

    def _create_new_merge(self, neo4j, lower_node: Dict, node_type: str) -> str:
        """创建新Merge节点"""
        main_type, sub_type = node_type.split('-') if '-' in node_type else (node_type, None)

        merge_id = f"Merge_{main_type}_{int(time.time() * 1000)}"

        labels = ['Merge', main_type]
        if sub_type:
            labels.append(sub_type)

        properties = lower_node['properties'].copy()
        properties['ID'] = merge_id
        properties['name'] = lower_node['name']
        properties['source'] = [lower_node['ID']]
        if lower_node.get('embedding'):
            properties['embedding'] = lower_node['embedding']

        neo4j.create_node(labels, properties)
        return merge_id

    def _remove_region_from_name(self, name: str) -> str:
        """从数据节点名称中去掉区域描述"""
        region_patterns = [
            r'^[^市县区省]+[市县区省]',
            r'^[^地区]+地区',
            r'^[^自治区]+自治区',
            r'^[^特别行政区]+特别行政区'
        ]

        cleaned_name = name
        for pattern in region_patterns:
            cleaned_name = re.sub(pattern, '', cleaned_name)

        return cleaned_name.strip()

    def _normalize_region_name(self, name: str) -> str:
        """规范化区域名称，实现：Beijing/beijing/北京/北京市 → 统一形式"""
        # 1. 转小写（处理英文）
        name_lower = name.lower().strip()
        
        # 2. 去除行政后缀
        suffixes = ['市', '省', '县', '区', '自治区', '特别行政区', '地区']
        normalized = name_lower
        for suffix in suffixes:
            if normalized.endswith(suffix):
                normalized = normalized[:-len(suffix)]
                break
        
        return normalized.strip()
    
    # ==================== 关系传递和权重计算 ====================

    def _connect_to_preset(self, neo4j):
        """连接流程类Merge到对应的Preset"""
        for sub_type, preset_id in self.type_to_preset.items():
            query = f"""
            MATCH (preset:Preset {{ID: $preset_id}})
            MATCH (merge:Merge:流程:`{sub_type}`)
            WHERE NOT (preset)-[:包含子流程]->(merge)
            MERGE (preset)-[:包含子流程]->(merge)
            RETURN count(merge) AS count
            """
            result = neo4j.graph.run(query, preset_id=preset_id).data()
            count = result[0]['count'] if result else 0
            if count > 0:
                print(f"        连接 {sub_type}: {count} 个Merge节点")

    def _inherit_relationships(self, neo4j, paper_id: str, fusion_mapping: Dict[str, str]):
        """传递关系到Merge层"""

        # ===== 1120修改：过滤不参与知识融合的节点及其关系 =====
        query = """
        MATCH (source:Lower)-[r]->(target:Lower)
        WHERE source.ID =~ $pattern
          AND target.ID =~ $pattern
          AND NOT source:方法
          AND NOT source:函数
          AND NOT source:参数
          AND NOT source:算子
          AND NOT target:方法
          AND NOT target:函数
          AND NOT target:参数
          AND NOT target:算子
        RETURN source.ID AS source_id, target.ID AS target_id, type(r) AS rel_type
        """
        # ===== 1120修改结束 =====

        pattern = f".*_{paper_id}_.*"
        result = neo4j.graph.run(query, pattern=pattern).data()
        print(f"      找到 {len(result)} 个Lower层关系")

        created_relations = set()

        for record in result:
            source_lower_id = record['source_id']
            target_lower_id = record['target_id']
            rel_type = record['rel_type']

            source_merge_id = fusion_mapping.get(source_lower_id)
            target_merge_id = fusion_mapping.get(target_lower_id)

            if not source_merge_id:
                print(f"      警告: 找不到源节点映射 {source_lower_id}")
            if not target_merge_id:
                print(f"      警告: 找不到目标节点映射 {target_lower_id}")

            if not source_merge_id or not target_merge_id:
                continue

            if source_merge_id == target_merge_id:
                continue

            relation_key = (source_merge_id, target_merge_id, rel_type)
            if relation_key in created_relations:
                continue

            create_rel_query = f"""
            MATCH (source:Merge {{ID: $source_id}})
            MATCH (target:Merge {{ID: $target_id}})
            MERGE (source)-[:`{rel_type}`]->(target)
            """
            neo4j.graph.run(create_rel_query,
                            source_id=source_merge_id,
                            target_id=target_merge_id)

            created_relations.add(relation_key)

        print(f"      传递了 {len(created_relations)} 个关系")

    def _recalculate_all_weights(self, neo4j):
        """重新计算所有边的权重"""
        print("      计算Preset->Merge流程的边权重...")
        for sub_type, preset_id in self.type_to_preset.items():
            self._recalculate_edge_weights_for_preset(neo4j, preset_id, sub_type)

        print("      计算Merge流程->其他Merge的边权重...")
        self._recalculate_edge_weights_for_merge_children(neo4j)

    def _recalculate_edge_weights_for_preset(self, neo4j, preset_id: str, sub_type: str):
        """计算Preset到Merge流程的边权重"""
        query = f"""
        MATCH (preset:Preset {{ID: $preset_id}})-[r:包含子流程]->(merge:Merge:流程:`{sub_type}`)
        RETURN elementId(r) AS rel_id, size(merge.source) AS source_count
        """
        result = neo4j.graph.run(query, preset_id=preset_id).data()

        if not result:
            return

        total_source = sum(r['source_count'] for r in result)
        if total_source == 0:
            return

        for record in result:
            weight = record['source_count'] / total_source
            rel_id = record['rel_id']

            update_query = """
            MATCH ()-[r]->()
            WHERE elementId(r) = $rel_id
            SET r.weight = $weight
            """
            neo4j.graph.run(update_query, rel_id=rel_id, weight=weight)

    def _recalculate_edge_weights_for_merge_children(self, neo4j):
        """计算所有Merge节点到其他Merge的边权重"""
        query = """
        MATCH (node:Merge)
        RETURN node.ID AS node_id
        """
        nodes = neo4j.graph.run(query).data()

        for node_rec in nodes:
            node_id = node_rec['node_id']

            query = """
            MATCH (node:Merge {ID: $node_id})-[r]->(target:Merge)
            RETURN elementId(r) AS rel_id, size(target.source) AS source_count
            """
            result = neo4j.graph.run(query, node_id=node_id).data()

            if not result:
                continue

            total_source = sum(r['source_count'] for r in result)
            if total_source == 0:
                continue

            for record in result:
                weight = record['source_count'] / total_source
                rel_id = record['rel_id']

                update_query = """
                MATCH ()-[r]->()
                WHERE elementId(r) = $rel_id
                SET r.weight = $weight
                """
                neo4j.graph.run(update_query, rel_id=rel_id, weight=weight)

    def get_step_name(self) -> str:
        return "知识融合"
