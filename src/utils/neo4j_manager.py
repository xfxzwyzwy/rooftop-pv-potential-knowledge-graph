# src/utils/neo4j_manager.py
from py2neo import Graph, Node, Relationship
from typing import Optional, List, Dict


class Neo4jManager:
    """Neo4j数据库管理器"""

    def __init__(self, uri: str, database: str, user: str, password: str):
        """
        初始化Neo4j连接

        Args:
            uri: Neo4j连接URI
            database: 数据库名称
            user: 用户名
            password: 密码
        """
        self.graph = Graph(uri, name=database, auth=(user, password))

    def node_exists(self, node_id: str) -> bool:
        """
        检查节点是否已存在

        Args:
            node_id: 节点ID

        Returns:
            是否存在
        """
        node = self.graph.nodes.match(ID=node_id).first()
        return node is not None

    def create_node(self, labels: List[str], properties: Dict) -> Node:
        """
        创建节点

        Args:
            labels: 标签列表
            properties: 节点属性

        Returns:
            创建的节点对象
        """
        node = Node(*labels, **properties)
        self.graph.create(node)
        return node

    def get_node_by_id(self, node_id: str) -> Optional[Node]:
        """
        根据ID获取节点

        Args:
            node_id: 节点ID

        Returns:
            节点对象，不存在返回None
        """
        return self.graph.nodes.match(ID=node_id).first()

    # def create_relationship(self, start_node: Node, end_node: Node,
    #                         rel_type: str, properties: Dict = None) -> Relationship:
    #     """
    #     创建关系
    #
    #     Args:
    #         start_node: 起始节点
    #         end_node: 结束节点
    #         rel_type: 关系类型
    #         properties: 关系属性
    #
    #     Returns:
    #         创建的关系对象
    #     """
    #     if properties:
    #         rel = Relationship(start_node, rel_type, end_node, **properties)
    #     else:
    #         rel = Relationship(start_node, rel_type, end_node)
    #     self.graph.create(rel)
    #     return rel
    def create_relationship(self, start_node: Node, end_node: Node,
                            rel_type: str, properties: Dict = None) -> None:
        start_id = start_node['ID']
        end_id = end_node['ID']

        if properties:
            props_str = ", ".join([f"r.`{k}` = ${k}" for k in properties.keys()])
            query = f"""
            MATCH (start {{ID: $start_id}})
            MATCH (end {{ID: $end_id}})
            CREATE (start)-[r:`{rel_type}`]->(end)
            SET {props_str}
            """
            params = {"start_id": start_id, "end_id": end_id, **properties}
        else:
            query = f"""
            MATCH (start {{ID: $start_id}})
            MATCH (end {{ID: $end_id}})
            CREATE (start)-[r:`{rel_type}`]->(end)
            """
            params = {"start_id": start_id, "end_id": end_id}

        self.graph.run(query, **params)

    # def relationship_exists(self, start_node: Node, end_node: Node, rel_type: str) -> bool:
    #     """
    #     检查关系是否已存在
    #
    #     Args:
    #         start_node: 起始节点
    #         end_node: 结束节点
    #         rel_type: 关系类型
    #
    #     Returns:
    #         是否存在
    #     """
    #     query = f"""
    #     MATCH (start)-[r:`{rel_type}`]->(end)
    #     WHERE elementId(start) = $start_id AND elementId(end) = $end_id
    #     RETURN r
    #     """
    #     result = self.graph.run(query,
    #                             start_id=start_node.identity,
    #                             end_id=end_node.identity).data()
    #     return len(result) > 0
    def relationship_exists(self, start_node: Node, end_node: Node, rel_type: str) -> bool:
        start_id = start_node['ID']
        end_id = end_node['ID']
        query = f"""
        MATCH (start {{ID: $start_id}})-[r:`{rel_type}`]->(end {{ID: $end_id}})
        RETURN r
        """
        result = self.graph.run(query, start_id=start_id, end_id=end_id).data()
        return len(result) > 0

    def get_unique_labels(self) -> List[str]:
        """
        获取所有唯一标签

        Returns:
            标签列表
        """
        query = """
        MATCH (n:Lower)
        WHERE n.embedding IS NOT NULL
        UNWIND labels(n) AS label
        WITH DISTINCT label
        WHERE label <> 'Lower'
        RETURN label
        ORDER BY label
        """
        result = self.graph.run(query).data()
        return [record['label'] for record in result]

    def index_exists(self, index_name: str) -> bool:
        """
        检查索引是否存在

        Args:
            index_name: 索引名称

        Returns:
            是否存在
        """
        query = "SHOW INDEXES"
        result = self.graph.run(query).data()
        return any(idx['name'] == index_name for idx in result)

    def create_vector_index(self, index_name: str, label: str,
                            property_name: str = 'embedding',
                            dimension: int = 1024,
                            similarity: str = 'cosine'):
        """
        创建向量索引

        Args:
            index_name: 索引名称
            label: 节点标签
            property_name: 向量属性名称
            dimension: 向量维度
            similarity: 相似度函数
        """
        query = f"""
        CALL db.index.vector.createNodeIndex(
            '{index_name}',
            '{label}',
            '{property_name}',
            {dimension},
            '{similarity}'
        )
        """
        self.graph.run(query)

    def get_node_count_by_label(self, label: str) -> int:
        """
        获取指定标签的节点数量

        Args:
            label: 标签

        Returns:
            节点数量
        """
        query = f"MATCH (n:`{label}`) RETURN count(n) as count"
        result = self.graph.run(query).data()
        return result[0]['count'] if result else 0

    def clear_all(self):
        """删除数据库中的所有节点和关系"""
        self.graph.run("MATCH (n) DETACH DELETE n")

    def drop_vector_index(self, index_name: str):
        """
        删除向量索引

        Args:
            index_name: 索引名称
        """
        try:
            query = f"DROP INDEX `{index_name}`"
            self.graph.run(query)
            print(f"    成功删除索引: {index_name}")
        except Exception as e:
            # 如果按名称删除失败，尝试查找并删除所有相关索引
            print(f"    按名称删除失败，尝试查找相关索引...")
            try:
                # 查找所有索引
                all_indexes = self.graph.run("SHOW INDEXES").data()
                for idx in all_indexes:
                    # 检查是否是Preset标签的embedding索引
                    if 'Preset' in str(idx.get('labelsOrTypes', [])) and 'embedding' in str(idx.get('properties', [])):
                        idx_name = idx.get('name')
                        print(f"    找到相关索引: {idx_name}")
                        self.graph.run(f"DROP INDEX `{idx_name}`")
                        print(f"    已删除: {idx_name}")
            except Exception as e2:
                print(f"    删除索引失败: {e2}")

    def execute_query(self, query: str, parameters: Dict = None) -> List[Dict]:
        """执行 Cypher 查询"""
        result = self.graph.run(query, parameters or {})
        return result.data()

    def delete_node_by_id(self, node_id: str) -> bool:
        """
        根据ID删除节点及其所有关系

        Args:
            node_id: 节点ID

        Returns:
            节点存在并成功删除返回True，节点不存在返回False
        """
        if not self.node_exists(node_id):
            return False
        query = "MATCH (n {ID: $node_id}) DETACH DELETE n"
        self.graph.run(query, node_id=node_id)
        return True

