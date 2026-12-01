# kg_Application_main_conclusion.py
# 结论型查询流水线：从知识图谱中检索已有的区域光伏评估结论，由大模型整合成回答

import os
import re
from openai import OpenAI
from py2neo import Graph
from src.KGApplicationSteps.step1_keyword_matching import KeywordMatchingStep
from config import get_config


# ─────────────────────────────────────────────
# Step 2: 区域匹配
# ─────────────────────────────────────────────

def normalize_region_name(name: str) -> str:
    """
    从条件关键词中提取核心地名（去掉"中国"前缀、去掉省/市/区等后缀），
    用于宽松的字符串包含匹配。
    例："中国上海市" -> "上海"
        "上海市"     -> "上海"
        "Shanghai City" -> "Shanghai"
    """
    name = name.strip()
    # 去掉"中国"前缀
    name = re.sub(r'^中国', '', name)
    # 去掉常见行政后缀（保留核心词）
    name = re.sub(r'(省|市|区|县|自治区|特别行政区|旗|州|盟|City|Province)$', '', name, flags=re.IGNORECASE)
    return name.strip()


def find_region_node(graph: Graph, region_keyword: str):
    """
    在 Merge/区域 节点中做宽松字符串匹配。
    匹配逻辑：
      - 节点 name 包含核心词，或核心词包含节点 name（处理缩写）
      - 同时支持中英文：对英文输入也做 CONTAINS 匹配
    返回匹配到的节点列表（每项含 id、name）。
    """
    core = normalize_region_name(region_keyword)

    query = """
        MATCH (r:Merge:区域)
        WHERE r.name CONTAINS $core
           OR $core CONTAINS r.name
           OR toLower(r.name) CONTAINS toLower($core)
           OR toLower($core) CONTAINS toLower(r.name)
        RETURN id(r) AS node_id, r.name AS name
    """
    results = graph.run(query, core=core).data()
    return results


# ─────────────────────────────────────────────
# Step 3: 知识图谱查询
# ─────────────────────────────────────────────

def extract_paper_id(source_item: str) -> str:
    """
    从 source 列表中的单个值提取论文 ID。
    例：'PVRegion_003_99081' -> 'Paper_003'
    规则：按下划线分割，取第二段，拼成 Paper_XXX
    """
    parts = source_item.split('_')
    if len(parts) >= 2:
        return f"Paper_{parts[1]}"
    return None


def query_pv_conclusions(graph: Graph, region_node_name: str):
    """
    查询指定区域节点关联的所有 Merge/区域光伏 结论节点及其全部属性。
    关系路径：(Merge/区域)-[:重要结论]->(Merge/区域光伏)
    """
    query = """
        MATCH (r:Merge:区域)-[:重要结论]->(pv:Merge:区域光伏)
        WHERE r.name = $region_name
        RETURN pv
    """
    results = graph.run(query, region_name=region_node_name).data()

    pv_nodes = []
    for row in results:
        node = row['pv']
        props = dict(node)  # 获取节点所有属性
        pv_nodes.append(props)

    return pv_nodes


def query_paper_titles(graph: Graph, pv_nodes: list) -> dict:
    """
    从光伏节点的 source 属性中提取论文 ID，查询对应论文的标题。
    返回 {paper_id: paper_title} 字典。
    """
    paper_map = {}

    for node in pv_nodes:
        source_list = node.get('source', [])
        if isinstance(source_list, str):
            # 以防万一 source 是字符串形式
            source_list = [source_list]

        for source_item in source_list:
            paper_id = extract_paper_id(source_item)
            if paper_id and paper_id not in paper_map:
                result = graph.run(
                    "MATCH (p:论文) WHERE p.ID = $pid RETURN p.name AS title",
                    pid=paper_id
                ).data()
                if result:
                    paper_map[paper_id] = result[0]['title']
                else:
                    paper_map[paper_id] = "（未找到论文标题）"

    return paper_map


# ─────────────────────────────────────────────
# Step 4: 大模型生成回答
# ─────────────────────────────────────────────

def build_prompt(user_query: str, region_name: str, pv_nodes: list, paper_map: dict,
                 target_keywords: list) -> str:
    """
    构造发给大模型的 prompt。
    每个光伏结论节点单独呈现，并附上其对应的论文信息，
    要求大模型只针对用户问题中的目标关键词作答，按"根据《论文X》，……"分段输出。
    """

    skip_keys = {'name', 'embedding', 'source'}
    target_keywords_str = "、".join(target_keywords) if target_keywords else "用户所询问的内容"

    nodes_text = ""
    for i, node in enumerate(pv_nodes, 1):

        # 该节点对应的论文标题列表
        source_list = node.get('source', [])
        if isinstance(source_list, str):
            source_list = [source_list]

        paper_titles = []
        for s in source_list:
            pid = extract_paper_id(s)
            if pid and pid in paper_map:
                paper_titles.append(f"《{paper_map[pid]}》")
            elif pid:
                paper_titles.append(f"《{pid}》")

        paper_label = "、".join(paper_titles) if paper_titles else "（来源未知）"

        nodes_text += f"\n【数据块 {i}】来源论文：{paper_label}\n"
        nodes_text += f"  节点名称: {node.get('name', '无')}\n"

        other_props = {k: v for k, v in node.items() if k not in skip_keys}
        if other_props:
            nodes_text += "  属性数据:\n"
            for k, v in other_props.items():
                nodes_text += f"    - {k}: {v}\n"

    prompt = f"""你是一个知识图谱问答助手，负责根据从知识图谱中检索到的结论数据，精准回答用户的问题。

Question：{user_query}
用户想查询的核心内容（目标关键词）：{target_keywords_str}
Target region：{region_name}

以下是从知识图谱检索到的光伏评估数据，每个数据块来自不同的论文：
{nodes_text}

回答要求：
1. 你的回答必须聚焦于目标关键词"{target_keywords_str}"，只回答用户问的那件事，不要主动扩展到其他内容。
2. 数据块中与目标关键词无关的属性，一律忽略，不得在回答中提及。
3. 每个含有相关信息的数据块单独成一段，段首以"根据《论文标题》，"开头。
4. 用专业、自然的语言描述结论，不要直接罗列原始键值对或属性名称。
5. 如果某个数据块中没有与目标关键词相关的信息，直接跳过，不输出该段。
6. 如果所有数据块均无相关信息，如实告知用户"当前知识图谱中未找到关于{target_keywords_str}的相关数据"。
7. 生成的回答请使用英文撰写。

请直接给出回答："""

    return prompt


def generate_answer(client: OpenAI, model: str, prompt: str, temperature: float, max_tokens: int) -> str:
    """调用大模型生成最终回答"""
    completion = client.chat.completions.create(
        model=model,
        messages=[
            {'role': 'system', 'content': '你是一个专业的区域光伏潜力评估问答助手。'},
            {'role': 'user', 'content': prompt}
        ],
        temperature=temperature,
        max_tokens=max_tokens,
        stream=False
    )
    return completion.choices[0].message.content.strip()


# ─────────────────────────────────────────────
# 主入口
# ─────────────────────────────────────────────

def main():
    # ！！！用户只需要修改这一行：输入查询问题 ！！！
    USER_QUERY = "How large is the rooftop photovoltaic power generation potential in Shanghai?"
    # USER_QUERY = "How large is the rooftop photovoltaic power generation potential in Wuhan?"

    print("=" * 60)
    print("📋 基于知识图谱的结论型查询流水线")
    print("=" * 60)

    # ── 初始化配置 ──────────────────────────────
    config = get_config()

    # ── 初始化 LLM 客户端 ───────────────────────
    client = OpenAI(
        api_key=config.get('dashscope_api_key', ''),
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1"
    )
    extraction_model = config.get('extraction_model', 'qwen-turbo')
    temperature = config.get('extraction_temperature', 0.1)
    max_tokens = config.get('extraction_max_tokens', 2000)

    # ── 初始化 Neo4j 连接 ───────────────────────
    graph = Graph(
        config.get('neo4j_uri', 'bolt://localhost:7687'),
        auth=(
            config.get('neo4j_user', 'neo4j'),
            config.get('neo4j_password', '')
        )
    )

    # ── 初始化 context ──────────────────────────
    context = {
        'user_query': USER_QUERY,
        'config': config,
        'condition_keywords': [],
        'region_info': None,
        'all_matches': [],
        'tried_nodes': set(),
        'user_input_cache': {},
        'region_mapper_path': config.get('region_mapper_path', 'data/basic/行政区划.xlsx'),
        'execution_log': [],
    }

    # ══════════════════════════════════════════
    # Step 1: 关键词提取（复用现有 Step）
    # ══════════════════════════════════════════
    print("\n" + "=" * 50)
    print("🎯 Step 1: 关键词提取")
    print("=" * 50)

    step1 = KeywordMatchingStep()
    try:
        step1.execute(context)
    except Exception as e:
        print(f"❌ 关键词提取失败: {e}")
        return

    condition_keywords = context.get('condition_keywords', [])
    region_info = context.get('region_info')

    print(f"目标关键词: {context.get('keyword_matching_result', {}).get('target_keywords', [])}")
    print(f"条件关键词: {condition_keywords}")

    # ══════════════════════════════════════════
    # Step 2: 区域匹配
    # ══════════════════════════════════════════
    print("\n" + "=" * 50)
    print("🎯 Step 2: 区域节点匹配")
    print("=" * 50)

    # 优先使用经过消歧的标准地名；若没有则从条件关键词中找地名
    if region_info:
        region_keyword = region_info.get('standard_name') or region_info.get('display_name', '')
    else:
        # 没有经过消歧，直接从条件关键词里找第一个地名
        from src.utils.region_mapper import get_region_mapper
        region_mapper = get_region_mapper(context['region_mapper_path'])
        region_keyword = ''
        for kw in condition_keywords:
            try:
                if region_mapper.find(kw):
                    region_keyword = kw
                    break
            except Exception:
                pass

    if not region_keyword:
        print("❌ 未能从查询中识别出地区信息，无法继续查询")
        return

    print(f"🔍 正在匹配区域: {region_keyword}")
    matched_regions = find_region_node(graph, region_keyword)

    if not matched_regions:
        print(f"❌ 知识图谱中未找到与 '{region_keyword}' 匹配的区域节点")
        return

    # 展示候选区域，让用户选择（若只有一个则自动确认）
    if len(matched_regions) == 1:
        selected_region = matched_regions[0]
        print(f"✅ 自动匹配到区域节点: {selected_region['name']}")
    else:
        print(f"找到 {len(matched_regions)} 个候选区域节点:")
        for idx, r in enumerate(matched_regions, 1):
            print(f"  {idx}. {r['name']}")
        choice = input("请输入编号选择区域 (默认选1): ").strip()
        try:
            choice_idx = int(choice) - 1 if choice else 0
            selected_region = matched_regions[choice_idx]
        except (ValueError, IndexError):
            selected_region = matched_regions[0]
        print(f"✅ 已选择区域节点: {selected_region['name']}")

    region_node_name = selected_region['name']

    # ══════════════════════════════════════════
    # Step 3: 知识图谱查询
    # ══════════════════════════════════════════
    print("\n" + "=" * 50)
    print("🎯 Step 3: 查询光伏结论节点及论文信息")
    print("=" * 50)

    pv_nodes = query_pv_conclusions(graph, region_node_name)

    if not pv_nodes:
        print(f"❌ 区域 '{region_node_name}' 下未找到任何光伏评估结论节点")
        return

    print(f"✅ 找到 {len(pv_nodes)} 个光伏结论节点")

    # 查询论文标题
    paper_map = query_paper_titles(graph, pv_nodes)
    if paper_map:
        print(f"✅ 关联论文: {list(paper_map.keys())}")

    # ══════════════════════════════════════════
    # Step 4: 大模型生成回答
    # ══════════════════════════════════════════
    print("\n" + "=" * 50)
    print("🎯 Step 4: 大模型生成回答")
    print("=" * 50)

    target_keywords = context.get('keyword_matching_result', {}).get('target_keywords', [])
    prompt = build_prompt(USER_QUERY, region_node_name, pv_nodes, paper_map, target_keywords)

    try:
        answer = generate_answer(client, extraction_model, prompt, temperature, max_tokens)
    except Exception as e:
        print(f"❌ 大模型调用失败: {e}")
        return

    print("\n" + "=" * 60)
    print("💡 回答:")
    print("=" * 60)
    print(answer)
    print("=" * 60)

    # 可选：保存回答到文件
    os.makedirs("output", exist_ok=True)
    output_path = "output/conclusion_answer.txt"
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(f"Question：{USER_QUERY}\n")
        # f.write(f"Target Region：{region_node_name}\n")
        f.write("=" * 60 + "\n")
        f.write(answer)
    print(f"\n📄 回答已保存至: {output_path}")


if __name__ == "__main__":
    main()