# Pipeline/src/ApplicationSteps/step1_keyword_matching.py
# from src.utils.deepseek_client import DeepSeekClient
from openai import OpenAI
from src.utils.embedding_manager import EmbeddingManager
from py2neo import Graph
import re
import json
import os
from typing import List, Dict, Any, Tuple
from src.utils.region_disambiguator import RegionDisambiguator
from src.utils.region_mapper import get_region_mapper
from src.utils.keyword_preprocessor import normalize_keyword_map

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
        matcher = create_keyword_matcher(config)
        # 执行匹配
        user_query = context['user_query']
        result = matcher.find_best_matches(user_query)

        if result["success"] and result["best_matches"]:
            best_match = result["best_matches"][0]
            start_node_id = best_match["parameter_id"]

            context['start_node_id'] = start_node_id
            context['keyword_matching_result'] = result
            # ===== 20260309修改 开始 =====
            # 旧：condition_keywords 是平铺列表，语义未绑定
            # 新：condition_keyword_map 是 {参数名: 关键词值} 的字典，直接可用
            # context['condition_keyword_map'] = result.get('condition_keyword_map', {})
            raw_keyword_map = result.get('condition_keyword_map', {})
            context['condition_keyword_map'] = normalize_keyword_map(raw_keyword_map)
            # 保留 condition_keywords 作为兼容（其他地方如有引用不报错）
            context['condition_keywords'] = list(result.get('condition_keyword_map', {}).values())
            # ===== 20260309修改 结束 =====
            context['region_info'] = result.get('region_info')
            context['all_matches'] = result["best_matches"]

            # 显示地区消歧结果
            if result.get('region_info'):
                region_info = result['region_info']
                # print(f"\n📍 地区信息: {region_info['display_name']}")
                # print(f"   province='{region_info.get('province', '')}'")
                # print(f"   city='{region_info.get('city', '')}'")
                # print(f"   county='{region_info.get('county', '')}'")
        else:
            raise Exception(f"未找到匹配的参数节点: {result.get('error', '未知错误')}")


class TargetKeywordMatcher:
    """目标关键词匹配器 - 专门处理目标关键词与知识图谱参数的匹配"""

    def __init__(self, config, graph_connection):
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
            # print("成功从文件加载提示词")
            return content
        except Exception as e:
            raise Exception(f"读取提示词文件失败: {e}")


    def extract_target_and_condition_keywords(self, user_query: str) -> Tuple[List[str], Dict[str, str]]:
        """使用大模型从用户查询中提取目标关键词和条件关键词映射"""
        # prompt = self.keyword_extraction_prompt.format(user_query=user_query)
        prompt = self.keyword_extraction_prompt.replace('{user_query}', user_query)
        try:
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
            response = completion.choices[0].message.content

            # print("response:",response)
            return self._parse_llm_response(response)
        except Exception as e:
            print(f"❌ 大模型关键词提取失败: {e}")
            return [], {}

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

    def find_best_matches(self, user_query: str, top_k: int = 3) -> Dict[str, Any]:
        """找到与用户查询最匹配的参数节点"""
        print(f"\n🔍 查询: {user_query}")

        # ===== 20260309修改 开始 =====
        # 旧：target_keywords, condition_keywords = ... 返回两个列表
        # 新：condition_keyword_map 是字典，参数名已在提取时绑定
        target_keywords, condition_keyword_map = self.extract_target_and_condition_keywords(user_query)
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



        # 3. 获取知识图谱参数节点
        parameter_nodes = self.get_all_parameter_nodes()

        if not parameter_nodes:
            return {
                "success": False,
                "error": "知识图谱中未找到参数节点",
                "user_query": user_query
            }

        # 4. 计算语义相似度
        scored_parameters = self.calculate_semantic_similarity(target_keywords, parameter_nodes)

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
            "embedding_model_used": self.embedding_model
        }

        return result

    def get_all_parameter_nodes(self) -> List[Dict[str, Any]]:
        """从知识图谱获取所有参数节点(包含嵌入向量)- 仅返回非孤立节点"""
        query = """
        MATCH (n:参数) 
        WHERE EXISTS((n)--())
        RETURN n.ID as id, n.name as name, n.参数描述 as description, n.embedding as embedding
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
            embedding_mgr = EmbeddingManager(self.dashscope_api_key)
            embedding = embedding_mgr.generate_embedding(text)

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


def create_keyword_matcher(config: dict) -> TargetKeywordMatcher:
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
    matcher = TargetKeywordMatcher(config, graph)

    return matcher