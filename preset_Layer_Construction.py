"""
预置 ER 文件导入程序
功能：将 data/preset/preset_ER.txt 导入到 Neo4j 数据库
注意：执行前会清空整个数据库，此程序只需执行一次
"""

import os
import sys

# 添加项目根目录到 Python 路径
project_root = os.path.dirname(os.path.abspath(__file__))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from config import get_config
from src.utils.neo4j_manager import Neo4jManager
from src.utils.embedding_manager import EmbeddingManager
from src.utils.er_parser import ERParser


class PresetERImporter:
    """预置 ER 文件导入器"""
    
    def __init__(self, config):
        """初始化导入器"""
        self.config = config
        
        # 初始化管理器
        self.neo4j = Neo4jManager(
            uri=config['neo4j_uri'],
            database=config['neo4j_database'],
            user=config['neo4j_user'],
            password=config['neo4j_password']
        )
        
        self.embedding = EmbeddingManager(
            api_key=config['dashscope_api_key']
        )
        
        # preset_ER.txt 文件路径
        self.preset_er_path = os.path.join(
            config['data_dir'], 
            'preset', 
            'preset_ER.txt'
        )
    
    def clear_database(self):
        """清空整个数据库"""
        print("\n" + "=" * 60)
        print("⚠️  准备清空整个 Neo4j 数据库")
        print("=" * 60)
        
        confirm = input("确认要删除所有节点和关系吗? (yes/no): ")
        
        if confirm.lower() == 'yes':
            self.neo4j.clear_all()
            print("✓ 数据库已清空")
            return True
        else:
            print("✗ 取消清空操作，程序终止")
            return False
    
    def import_preset_er(self):
        """导入 preset_ER.txt"""
        print("\n" + "=" * 60)
        print("开始导入 preset_ER.txt")
        print("=" * 60)
        
        # 检查文件是否存在
        if not os.path.exists(self.preset_er_path):
            print(f"❌ 错误：文件不存在 - {self.preset_er_path}")
            return False
        
        # 解析 ER 文件
        print(f"\n📄 正在解析: {self.preset_er_path}")
        parser = ERParser()
        
        try:
            nodes, edges = parser.parse_file(self.preset_er_path)
            print(f"✓ 解析成功：{len(nodes)} 个节点, {len(edges)} 个关系")
        except Exception as e:
            print(f"❌ 解析失败: {e}")
            return False
        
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
            
            # 生成 embedding（基于 name）
            name_text = properties.get('name', '')
            
            if name_text.strip():
                print(f"  正在为 '{name_text}' 生成 embedding...")
                
                # 生成原始 embedding
                embedding = self.embedding.generate_embedding(name_text)
                if embedding:
                    properties['embedding'] = embedding
                else:
                    print(f"    警告: embedding 生成失败")
                
                # 判断语言并生成双语 embedding
                is_chinese = self.embedding.is_chinese(name_text)
                
                if is_chinese:
                    # 原始为中文
                    properties['name_zh'] = name_text
                    
                    name_en = self.embedding.translate_text(name_text, target_lang='en')
                    if name_en:
                        properties['name_en'] = name_en
                        embedding_en = self.embedding.generate_embedding(name_en)
                        if embedding_en:
                            properties['embedding_en'] = embedding_en
                            properties['embedding_zh'] = embedding
                            print(f"    ✓ 双语: {name_text} / {name_en}")
                else:
                    # 原始为英文
                    properties['name_en'] = name_text
                    
                    name_zh = self.embedding.translate_text(name_text, target_lang='zh')
                    if name_zh:
                        properties['name_zh'] = name_zh
                        embedding_zh = self.embedding.generate_embedding(name_zh)
                        if embedding_zh:
                            properties['embedding_zh'] = embedding_zh
                            properties['embedding_en'] = embedding
                            print(f"    ✓ 双语: {name_text} / {name_zh}")
            
            # 提取标签
            labels = node_def.get('labels', ['Preset'])
            
            # 创建节点
            node = self.neo4j.create_node(labels, properties)
            created_nodes[node_id] = node
            print(f"  ✓ 创建节点: {labels} - {properties.get('name', node_id)}")
        
        # 创建关系
        print("\n步骤2: 创建关系...")
        created_relations = 0
        
        for edge_def in edges:
            start_id = edge_def['start_id']
            end_id = edge_def['end_id']
            rel_type = edge_def['type']
            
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
        
        # 创建向量索引
        print("\n步骤3: 创建向量索引...")
        self._create_vector_index()
        
        # 统计
        print("\n" + "=" * 60)
        print("导入完成！")
        print(f"节点数: {len(created_nodes)}")
        print(f"关系数: {created_relations}")
        print("=" * 60)
        
        return True
    
    def _create_vector_index(self):
        """创建向量索引"""
        index_name = "presetEntityIndex"
        
        print(f"  清理可能存在的旧索引: {index_name}")
        self.neo4j.drop_vector_index(index_name)
        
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


def main():
    """主函数"""
    print("=" * 60)
    print("预置 ER 文件导入程序")
    print("警告：此程序会清空整个数据库！")
    print("=" * 60)
    
    # 加载配置
    config = get_config()
    
    # 创建导入器
    importer = PresetERImporter(config)
    
    # 清空数据库
    if not importer.clear_database():
        return
    
    # 导入 preset_ER.txt
    success = importer.import_preset_er()
    
    if success:
        print("\n✅ 程序执行成功！")
    else:
        print("\n❌ 程序执行失败！")


if __name__ == "__main__":
    main()
