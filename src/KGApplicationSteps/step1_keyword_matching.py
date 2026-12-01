# Pipeline/src/ApplicationSteps/step1_keyword_matching.py
# from src.utils.deepseek_client import DeepSeekClient
from openai import OpenAI
from src.utils.embedding_manager import EmbeddingManager
from py2neo import Graph
import re
import json
import os
import time
from typing import List, Dict, Any, Tuple
from src.utils.api_usage_tracker import usage_value
from src.utils.region_disambiguator import RegionDisambiguator
from src.utils.region_mapper import get_region_mapper
from src.utils.keyword_preprocessor import normalize_keyword_map
from src.utils.economic_route_helper import route_economic_subset

class KeywordMatchingStep:
    """Step1: 关键词识别 - 找到用户查询对应的起始节点"""

    def get_step_name(self):
        return "Keyword recognition"

    def execute(self, context):
        # 从 context 获取 config
        config = context.get('config')
        if not config:
            raise Exception("context 中缺少 config 配置")

        # 创建匹配器
        # ===== 1120修改 开始：将Application级API统计器传入关键词匹配器 =====
        matcher = create_keyword_matcher(
            config,
            api_usage_tracker=config.get('_api_usage_tracker')
        )
        # ===== 1120修改 结束 =====
        # 执行匹配
        user_query = context['user_query']
        result = matcher.find_best_matches(user_query)

        if result["success"] and result["best_matches"]:
            best_match = result["best_matches"][0]
            start_node_id = best_match["parameter_id"]

            context['start_node_id'] = start_node_id
            context['keyword_matching_result'] = result

            raw_keyword_map = result.get('condition_keyword_map', {})
            
            try:
                normalized_keyword_map = normalize_keyword_map(raw_keyword_map)
            except Exception as e:
                print(f"⚠️ 条件参数标准化失败，保留原始结果: {e}")
                normalized_keyword_map = {}
            
            if not isinstance(normalized_keyword_map, dict):
                normalized_keyword_map = {}
            
            # 保留所有原始动态参数键，再用原有标准化结果覆盖对应键
            merged_keyword_map = dict(raw_keyword_map) if isinstance(raw_keyword_map, dict) else {}
            merged_keyword_map.update(normalized_keyword_map)
            
            context['condition_keyword_map'] = merged_keyword_map
            context['condition_keywords'] = list(merged_keyword_map.values())
            # ===== 1110修改 结束 =====
            context['region_info'] = result.get('region_info')
            context['all_matches'] = result["best_matches"]

            # 显示地区消歧结果
            if result.get('region_info'):
                region_info = result['region_info']
                # print(f"\n📍 地区信息: {region_info['display_name']}")
        else:
            raise Exception(f"未找到匹配的参数节点: {result.get('error', '未知错误')}")


class TargetKeywordMatcher:
    """目标关键词匹配器 - 专门处理目标关键词与知识图谱参数的匹配"""

    # ===== 1120修改：增加可选API统计器；不影响知识图谱构建等原有调用 =====
    def __init__(self, config, graph_connection, api_usage_tracker=None):
        # 从 config 获取配置
        api_key = config.get('dashscope_api_key', '')
        self.extraction_model = config.get('extraction_model', 'qwen-turbo')
        temperature = config.get('extraction_temperature', 0.1)
        max_tokens = config.get('extraction_max_tokens', 2000)
        region_mapper_path = config.get('region_mapper_path', 'data/basic/行政区划.xlsx')

        # 初始化 OpenAI 客户端（DashScope 兼容模式）
        self.client = OpenAI(
            api_key=api_key,
            base_url="https://dashscope.aliyuncs.com/compatible-mode/v1"
        )
        self.temperature = temperature
        self.max_tokens = max_tokens

        # 其他初始化
        self.graph = graph_connection
        # ===== 1120修改 开始：保存Application传入的API统计器 =====
        self.api_usage_tracker = api_usage_tracker
        # ===== 1120修改 结束 =====
        self.dashscope_api_key = api_key  # 用于 embedding
        self.embedding_model = config.get('embedding_model', 'text-embedding-v3')
        # self.keyword_extraction_prompt = self._load_prompt_from_file()
        self.keyword_extraction_prompt = self._load_prompt_from_file(config)

        # 初始化地区消歧器
        self.region_mapper = get_region_mapper(region_mapper_path)
        self.disambiguator = RegionDisambiguator(self.region_mapper)

    def _load_prompt_from_file(self, config) -> str:
        """从文件读取提示词"""
        prompt_dir = config.get('prompts_dir', '')
        prompt_file_path = os.path.join(prompt_dir, "TargetKeywordMatching_Prompt.txt")

        try:
            with open(prompt_file_path, 'r', encoding='utf-8') as f:
                content = f.read().strip()
                # ===== 1110修改 开始：检查动态提示词占位符 =====              
                required_placeholders = ['{parameter_schema}', '{user_query}']
                missing = [p for p in required_placeholders if p not in content]
                
                if missing:
                    raise ValueError(f"提示词缺少必要的动态占位符: {missing}")
                # ===== 1110修改 结束 =====
            return content
        except Exception as e:
            raise Exception(f"读取提示词文件失败: {e}")


    def extract_target_and_condition_keywords(
            self,
            user_query: str,
            parameter_nodes: List[Dict[str, Any]] = None
    ) -> Tuple[List[str], Dict[str, str]]:
        """使用大模型提取目标关键词和条件参数"""

        # 兼容原有调用方式
        if parameter_nodes is None:
            parameter_nodes = self.get_all_parameter_nodes()

        # 根据当前知识图谱参数节点生成Schema
        parameter_schema = self._build_parameter_schema(parameter_nodes)

        # 注入动态参数Schema和用户问题
        prompt = self.keyword_extraction_prompt.replace(
            '{parameter_schema}', parameter_schema
        )
        prompt = prompt.replace('{user_query}', user_query)

        try:
            # ===== 1120修改 开始：监测Step1关键词识别API的Token、耗时和费用 =====
            api_started = time.perf_counter()
            completion = self.client.chat.completions.create(
                model=self.extraction_model,
                messages=[
                    {'role': 'system', 'content': 'You are a helpful assistant.'},
                    {'role': 'user', 'content': prompt}
                ],
                temperature=self.temperature,
                max_tokens=self.max_tokens,
                stream=False
            )
            api_elapsed = time.perf_counter() - api_started

            usage = getattr(completion, 'usage', None)
            if self.api_usage_tracker is not None and usage is not None:
                input_tokens = usage_value(usage, 'prompt_tokens', 'input_tokens')
                output_tokens = usage_value(usage, 'completion_tokens', 'output_tokens')
                total_tokens = usage_value(usage, 'total_tokens') or (input_tokens + output_tokens)
                self.api_usage_tracker.record(
                    stage='step1_keyword_extraction',
                    model=self.extraction_model,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    total_tokens=total_tokens,
                    elapsed_seconds=api_elapsed
                )
            elif self.api_usage_tracker is not None:
                print("⚠️ Step1关键词识别API已返回，但响应中没有usage字段，无法准确登记Token和费用。")
            # ===== 1120修改 结束 =====

            response = completion.choices[0].message.content

            return self._parse_llm_response(response)

        except Exception as e:
            print(f"❌ 大模型关键词提取失败: {e}")
            return [], {}

    # ===== 1110修改 结束 =====

    def _parse_llm_response(self, response: str) -> Tuple[List[str], Dict[str, str]]:
        """解析大模型的响应，返回目标关键词列表和条件关键词字典"""
        target_keywords = []
        condition_keyword_map = {}

        lines = response.strip().split('\n')
        for line in lines:
            line = line.strip()
            if line.startswith('Target keyword：'):
                target_part = line.replace('Target keyword：', '').strip()
                target_keywords = self._extract_list_from_brackets(target_part)
            elif line.startswith('Conditional keywords：'):
                condition_part = line.replace('Conditional keywords：', '').strip()
                condition_keyword_map = self._extract_dict_from_braces(condition_part)

        return target_keywords, condition_keyword_map

    def _extract_list_from_brackets(self, text: str) -> List[str]:
        """从方括号中提取关键词列表"""
        bracket_match = re.search(r'\[(.*?)\]', text)
        if bracket_match:
            keywords_str = bracket_match.group(1)
            keywords = [kw.strip().strip('"\'') for kw in keywords_str.split(',')]
            return [kw for kw in keywords if kw]
        return []



    def _extract_dict_from_braces(self, text: str) -> Dict[str, str]:
        """从花括号中提取条件关键词字典"""
        brace_match = re.search(r'\{.*?\}', text, re.DOTALL)
        if brace_match:
            result = {}
            try:
                result = json.loads(brace_match.group(0))
            except (json.JSONDecodeError, ValueError):
                # 修复：同时匹配有引号的字符串值 和 无引号的数字/裸值
                pairs = re.findall(
                    r'"?([^":\s,{}]+)"?\s*:\s*(?:"([^"]*)"|([^",\s{}]+))',
                    brace_match.group(0)
                )
                for k, v_quoted, v_bare in pairs:
                    v = v_quoted if v_quoted != '' or v_bare == '' else v_bare
                    result[k] = v

            # 过滤空字符串值
            result = {k: v for k, v in result.items() if v != ""}
            return result
        return {}

    def _is_region_keyword(self, keyword: str) -> bool:
        """判断是否为地名关键词"""
        # 1. 检查后缀
        region_suffixes = ['省', '市', '区', '县', '自治区', '特别行政区', '旗', '州', '盟']
        if any(keyword.endswith(suffix) for suffix in region_suffixes):
            return True

        # 2. 使用 RegionMapper 验证
        try:
            result = self.region_mapper.find(keyword)
            return result is not None
        except:
            return False

    # ===== 1110修改 开始：动态生成参数Schema =====
    def _build_parameter_schema(self, parameter_nodes: List[Dict[str, Any]]) -> str:
        """根据Neo4j参数节点动态生成大模型使用的参数Schema"""

        schema_items = []

        for node in parameter_nodes:
            properties = node.get('properties') or {}

            if not isinstance(properties, dict):
                try:
                    properties = dict(properties)
                except (TypeError, ValueError):
                    properties = {}

            parameter_name = node.get('name') or properties.get('name') or ''
            parameter_id = node.get('id') or properties.get('ID') or ''
            description = (
                    node.get('description')
                    or properties.get('参数描述')
                    or properties.get('description')
                    or ''
            )

            # 动态读取已有节点属性，例如别名、单位、数据类型等
            # 不向大模型传递embedding向量
            metadata = {}

            for key, value in properties.items():
                if str(key).lower() in {
                    'embedding', 'embedding_vector', 'vector'
                }:
                    continue

                if key in {'ID', 'name', '参数描述', 'description'}:
                    continue

                if value is None or value == '':
                    continue

                metadata[str(key)] = value

            item = {
                # 必须与后续路径执行使用的参数name完全一致
                'parameter_key': str(parameter_name),
                'parameter_id': str(parameter_id),
                'description': str(description)
            }

            if metadata:
                item['metadata'] = metadata

            schema_items.append(item)

        return json.dumps(
            schema_items,
            ensure_ascii=False,
            indent=2,
            default=str
        )

    # ===== 1110修改 结束 =====
    def find_best_matches(self, user_query: str, top_k: int = 3) -> Dict[str, Any]:
        """找到与用户查询最匹配的参数节点"""
        print(f"\n🔍 查询: {user_query}")
        # ===== 1110修改 开始：读取当前知识图谱参数 =====
        parameter_nodes = self.get_all_parameter_nodes()

        if not parameter_nodes:
            return {
                "success": False,
                "error": "知识图谱中未找到可用的参数节点",
                "user_query": user_query
            }
        # ===== 1110修改 结束 =====

        # ===== 20260309修改 开始 =====
        # 旧：target_keywords, condition_keywords = ... 返回两个列表
        # 新：condition_keyword_map 是字典，参数名已在提取时绑定
        #target_keywords, condition_keyword_map = self.extract_target_and_condition_keywords(user_query)
        target_keywords, condition_keyword_map = self.extract_target_and_condition_keywords(
            user_query, parameter_nodes
        )
        print(f"Target keyword: {target_keywords}")
        print(f"Conditional keywords: {condition_keyword_map}")

        if not target_keywords:
            return {"success": False, "error": "未识别到目标关键词", "user_query": user_query}

        # 地名消歧：直接从 map 的 region 键处理，不再遍历列表查后缀
        disambiguated_region = None
        if 'region' in condition_keyword_map:
            region_text = condition_keyword_map['region']
            disambiguated_region = self.disambiguator.disambiguate(region_text)
            if disambiguated_region:
                condition_keyword_map['region'] = disambiguated_region['standard_name']
                print(f"✅ Standardized as: {disambiguated_region['display_name']}")
            else:
                return {"success": False, "error": "地名识别失败", "user_query": user_query}
        # ===== 20260309修改 结束 =====


        # 4. 计算语义相似度（经济类查询：先硬路由收窄到经济参数子集，再做 embedding）
        # 非经济查询或子集过小时，route_economic_subset 原样返回全集，绝不误伤非经济题
        routed_nodes = route_economic_subset(
            parameter_nodes,
            user_query,
            " ".join(target_keywords)
        )
        scored_parameters = self.calculate_semantic_similarity(target_keywords, routed_nodes)

        # 5. 排序并选择最佳匹配
        scored_parameters.sort(key=lambda x: x['similarity_score'], reverse=True)
        best_matches = scored_parameters[:top_k]

        # 6. 构建返回结果
        result = {
            "success": True,
            "user_query": user_query,
            "target_keywords": target_keywords,
            # ===== 20260309修改 开始 =====
            "condition_keyword_map": condition_keyword_map,  # 旧字段 condition_keywords 已移除
            # ===== 20260309修改 结束 =====
            "region_info": disambiguated_region,
            "best_matches": [
                {
                    "parameter_id": match["id"],
                    "parameter_name": match.get("name", ""),
                    "parameter_description": match.get("description", ""),
                    "similarity_score": round(match["similarity_score"], 4),
                    "matched_keywords": match["matched_keywords"]
                }
                for match in best_matches
            ],
            "total_parameters_searched": len(parameter_nodes),
            "routed_count": len(routed_nodes),  # 经经济路由后实际参与 embedding 的候选数
            "embedding_model_used": self.embedding_model
        }

        return result

    def get_all_parameter_nodes(self) -> List[Dict[str, Any]]:
        """从知识图谱获取所有已连接的参数节点及其属性"""

        query = """
        MATCH (n:参数)
        WHERE EXISTS((n)--())
        RETURN n.ID as id,
               n.name as name,
               n.参数描述 as description,
               n.embedding as embedding,
               properties(n) as properties
        """

        try:
            results = self.graph.run(query).data()
            return results
        except Exception as e:
            print(f"获取知识图谱参数节点失败: {e}")
            return []

    def calculate_semantic_similarity(self, target_keywords: List[str],
                                      parameter_nodes: List[Dict]) -> List[Dict[str, Any]]:
        """计算语义相似度"""
        if not target_keywords or not parameter_nodes:
            return []

        target_text = ' '.join(target_keywords)

        # 1. 只调用一次API：获取目标关键词的嵌入
        target_embedding = self._get_embedding(target_text)

        scored_parameters = []
        for node in parameter_nodes:
            # 2. 直接从知识图谱获取参数节点的预计算嵌入
            param_embedding = node.get('embedding')

            if not param_embedding:
                # 如果没有预计算嵌入，才实时计算
                param_text = f"{node.get('name', '')} {node.get('description', '')}".strip()
                param_embedding = self._get_embedding(param_text)

            # 3. 计算相似度(本地计算，无需API调用)
            similarity_score = self._cosine_similarity(target_embedding, param_embedding)

            scored_parameters.append({
                **node,
                'similarity_score': similarity_score,
                'matched_keywords': target_keywords
            })

        return scored_parameters

    def _get_embedding(self, text: str) -> List[float]:
        """获取文本嵌入"""
        try:
            # ===== 1120修改 开始：将Step1的Embedding调用纳入同一API统计器 =====
            embedding_mgr = EmbeddingManager(
                self.dashscope_api_key,
                usage_tracker=self.api_usage_tracker,
                model=self.embedding_model
            )
            embedding = embedding_mgr.generate_embedding(text)
            # ===== 1120修改 结束 =====

            if embedding:
                return embedding
            else:
                print(f"嵌入生成失败: {text}")
                return []
        except Exception as e:
            print(f"获取嵌入失败: {e}")
            return []

    def _cosine_similarity(self, vec1: List[float], vec2: List[float]) -> float:
        """计算余弦相似度"""
        import numpy as np
        v1 = np.array(vec1)
        v2 = np.array(vec2)
        return np.dot(v1, v2) / (np.linalg.norm(v1) * np.linalg.norm(v2))


# ===== 1120修改：增加可选API统计器参数，兼容原有单参数调用 =====
def create_keyword_matcher(config: dict, api_usage_tracker=None) -> TargetKeywordMatcher:
    """从配置创建关键词匹配器"""
    # 连接 Neo4j
    graph = Graph(
        config.get('neo4j_uri', 'bolt://localhost:7687'),
        auth=(
            config.get('neo4j_user', 'neo4j'),
            config.get('neo4j_password', '')
        )
    )

    # 创建匹配器
    matcher = TargetKeywordMatcher(
        config,
        graph,
        api_usage_tracker=api_usage_tracker
    )

    return matcher