# src/steps/step4_1_graph_import.py
import os
from .base_step import PipelineStep
from src.utils.neo4j_manager import Neo4jManager
from src.utils.er_parser import ERParser
from src.utils.embedding_manager import EmbeddingManager
from src.utils.llm_extractor import EntityValidator

class GraphImportStep(PipelineStep):
    """Step 4.1: 知识图谱入库"""

    def execute(self, context: dict, config: dict) -> None:
        """执行知识入库"""
        paper_id = context['paper_id']

        print(f"  开始导入知识图谱: {paper_id}")

        # 初始化管理器
        neo4j = Neo4jManager(
            uri=config['neo4j_uri'],
            database=config['neo4j_database'],
            user=config['neo4j_user'],
            password=config['neo4j_password']
        )

        embedding_mgr = EmbeddingManager(config['dashscope_api_key'], usage_tracker=config.get('_api_usage_tracker'))  # 1110修改

        # 读取ER文件
        extraction_dir = config['extraction_dir']

        # Method文件（增强版，包含算子信息）
        method_er_file = os.path.join(extraction_dir, f"{paper_id}_Method_ER.txt")
        # Conclusion文件
        conclusion_er_file = os.path.join(extraction_dir, f"{paper_id}_Conclusion_ER.txt")

        # ===== 1120修改：人工修改后的结构质检，入库前执行 =====
        validator = EntityValidator()
        base_timestamp = context.get('base_timestamp') or paper_id.split('_')[0]

        er_files = [
            (method_er_file, 'Method'),
            (conclusion_er_file, 'Conclusion')
        ]

        for er_file, section_name in er_files:
            if not os.path.exists(er_file):
                continue

            print(f"    开始{section_name}文件结构质检...")

            with open(er_file, 'r', encoding='utf-8') as f:
                original_result = f.read()

            if not original_result.strip():
                print(f"    警告: {section_name}文件为空，跳过质检")
                continue

            checked_result = validator.validate_and_fix(
                original_result, base_timestamp
            )

            # 将修复结果写回原文件
            if checked_result != original_result:
                with open(er_file, 'w', encoding='utf-8') as f:
                    f.write(checked_result)

            print(f"    {section_name}文件结构质检完成")

        # ===== 1120修改结束 =====

        all_nodes = []
        all_edges = []

        # 解析Method文件
        if os.path.exists(method_er_file):
            print(f"    解析Method文件...")
            method_nodes, method_edges = ERParser.parse_file(method_er_file)
            all_nodes.extend(method_nodes)
            all_edges.extend(method_edges)
            print(f"      找到 {len(method_nodes)} 个节点, {len(method_edges)} 个关系")
        else:
            print(f"    警告: Method文件不存在 - {method_er_file}")

        # 解析Conclusion文件
        if os.path.exists(conclusion_er_file):
            print(f"    解析Conclusion文件...")
            conclusion_nodes, conclusion_edges = ERParser.parse_file(conclusion_er_file)
            all_nodes.extend(conclusion_nodes)
            all_edges.extend(conclusion_edges)
            print(f"      找到 {len(conclusion_nodes)} 个节点, {len(conclusion_edges)} 个关系")
        else:
            print(f"    警告: Conclusion文件不存在 - {conclusion_er_file}")

        if not all_nodes:
            print(f"    错误: 未找到任何节点")
            return

        # 导入节点
        print(f"    导入节点...")
        stats = self._import_nodes(all_nodes, neo4j, embedding_mgr, config, paper_id)

        # 导入关系
        print(f"    导入关系...")
        rel_stats = self._import_relationships(all_edges, neo4j)

        # 更新向量索引
        print(f"    更新向量索引...")
        self._update_vector_indexes(neo4j)

        # 更新上下文
        context['imported_nodes'] = stats['created']
        context['skipped_nodes'] = stats['skipped']
        context['imported_relationships'] = rel_stats['created']

        # 输出统计
        print(f"  导入完成:")
        print(f"    新创建节点: {stats['created']}")
        print(f"    跳过节点: {stats['skipped']}")
        print(f"    创建关系: {rel_stats['created']}")
        print(f"    跳过关系: {rel_stats['skipped']}")


    def _import_nodes(self, nodes, neo4j, embedding_mgr, config, paper_id):
        """导入节点 - 批量处理embedding"""
        stats = {'created': 0, 'skipped': 0, 'embedding_failed': 0}

        # 第一步：对输入列表按ID去重
        seen_ids = set()

        unique_nodes = []
        for node_data in nodes:
            node_id = node_data['ID']
            if node_id not in seen_ids:
                seen_ids.add(node_id)
                unique_nodes.append(node_data)
            else:
                print(node_id)
                stats['skipped'] += 1

        # 第二步：筛选数据库中不存在的新节点
        new_nodes = []
        for node_data in unique_nodes:
            node_id = node_data['ID']
            if not neo4j.node_exists(node_id):
                new_nodes.append(node_data)
            else:
                stats['skipped'] += 1

        if not new_nodes:
            return stats

        # 第二步：批量生成embedding（每10个节点一批）
        batch_size = 10
        total_batches = (len(new_nodes) + batch_size - 1) // batch_size

        print(f"    批量生成 {len(new_nodes)} 个节点的embedding，分 {total_batches} 批...")

        # 按批次处理
        for batch_idx in range(total_batches):
            start_idx = batch_idx * batch_size
            end_idx = min((batch_idx + 1) * batch_size, len(new_nodes))
            batch_nodes = new_nodes[start_idx:end_idx]

            print(f"      处理第 {batch_idx + 1}/{total_batches} 批，{len(batch_nodes)} 个节点...")

            # 准备批量文本
            texts_to_embed = []
            for node_data in batch_nodes:
                node_name = node_data['name']
                properties = node_data['properties']
                embedding_text = node_name
                # if '概述' in properties:
                #     embedding_text += " " + properties['概述']
                texts_to_embed.append(embedding_text)

            # 批量调用embedding API
            embeddings = embedding_mgr.generate_batch_embedding_with_retry(texts_to_embed)

            # 第三步：创建当前批次的节点
            for i, node_data in enumerate(batch_nodes):
                node_id = node_data['ID']
                node_labels = node_data['labels']
                node_name = node_data['name']

                properties = {
                    'ID': node_id,
                    'name': node_name,
                    **node_data['properties']
                }

                # 添加embedding（如果批量生成成功）
                if embeddings and i < len(embeddings) and embeddings[i]:
                    properties['embedding'] = embeddings[i]
                else:
                    stats['embedding_failed'] += 1
                    print(f"      警告: 节点 {node_id} embedding生成失败")

                # 合并标签
                if isinstance(node_labels, list):
                    labels = node_labels + ['Lower', f'Paper_{paper_id}']
                else:
                    labels = [node_labels, 'Lower', f'Paper_{paper_id}']

                # 创建节点
                try:
                    neo4j.create_node(labels, properties)
                    stats['created'] += 1
                except Exception as e:
                    print(f"      错误: 创建节点失败 - {node_id}: {e}")

        return stats

    def _import_relationships(self, edges, neo4j):
        """导入关系"""
        stats = {'created': 0, 'skipped': 0, 'failed': 0}

        for edge_data in edges:
            start_id = edge_data['start_id']
            end_id = edge_data['end_id']
            rel_type = edge_data['type']

            # 查找节点
            start_node = neo4j.get_node_by_id(start_id)
            end_node = neo4j.get_node_by_id(end_id)

            if not start_node or not end_node:
                stats['failed'] += 1
                print(f"      警告: 节点不存在，跳过关系 {start_id} -> {end_id}")
                continue

            # 检查关系是否已存在
            if neo4j.relationship_exists(start_node, end_node, rel_type):
                stats['skipped'] += 1
                continue

            # 创建关系
            try:
                neo4j.create_relationship(start_node, end_node, rel_type)
                stats['created'] += 1
            except Exception as e:
                stats['failed'] += 1
                print(f"      错误: 创建关系失败 - {start_id} -> {end_id}: {e}")

        return stats

    def _update_vector_indexes(self, neo4j):
        """更新向量索引"""
        labels = neo4j.get_unique_labels()

        if not labels:
            print(f"      未找到需要索引的标签")
            return

        for label in labels:
            index_name = f"{label}NameIndex"

            if neo4j.index_exists(index_name):
                continue

            try:
                neo4j.create_vector_index(
                    index_name=index_name,
                    label=label,
                    property_name='embedding',
                    dimension=1024,
                    similarity='cosine'
                )
                print(f"      ✓ 创建索引: {index_name}")
            except Exception as e:
                if "AlreadyIndexedException" in str(e) or "already exists" in str(e).lower():
                    # 索引已存在，静默跳过
                    pass
                else:
                    print(f"警告: 索引创建失败 - {index_name}: {e}")

    def get_step_name(self) -> str:
        return "知识图谱入库"