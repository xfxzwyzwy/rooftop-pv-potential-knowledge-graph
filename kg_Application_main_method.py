# kg_Application_main_method.py
# 方法型查询流水线：提取任务关键词 -> Embedding匹配流程节点 -> 查询模型/工具/数据 -> 大模型生成回答

import os
import numpy as np
from openai import OpenAI
from py2neo import Graph
from config import get_config


# ─────────────────────────────────────────────
# Step 1: 任务关键词提取
# ─────────────────────────────────────────────

def extract_task_keyword(client: OpenAI, model: str, user_query: str, temperature: float) -> str:
    """
    用 LLM 从用户问题中提取核心指标名词。
    例："如何获取一个区域的屋顶光伏装机容量潜力？" -> "装机容量"
    """
    prompt = f"""你是一个信息提取助手。请从用户的问题中提取出最核心的**指标名词**。
    指标名词是用户真正想查询的那个量，通常是2-5个字的名词，不包含动词、地区、时间等修饰信息。

    示例：
    - 问题："如何获取一个区域的可用屋顶面积？" -> 指标："可用屋顶面积"
    - 问题："怎么计算建筑屋顶的光伏装机容量潜力？" -> 指标："装机容量"
    - 问题："如何评估区域的屋顶光伏发电量？" -> 指标："发电量"
    - 问题："如何识别适合安装光伏的建筑？" -> 指标："适合安装光伏的建筑"
    - 问题："如何计算屋顶光伏技术潜力？" -> 指标："技术潜力"

    请只输出指标名词本身，不要输出任何解释或标点符号。

    用户问题：{user_query}
    指标："""

    completion = client.chat.completions.create(
        model=model,
        messages=[
            {'role': 'system', 'content': '你是一个精准的信息提取助手，只输出提取结果，不做任何解释。'},
            {'role': 'user', 'content': prompt}
        ],
        temperature=temperature,
        max_tokens=50,
        stream=False
    )
    return completion.choices[0].message.content.strip()


# ─────────────────────────────────────────────
# Step 2: Embedding 相似性匹配流程节点
# ─────────────────────────────────────────────

def get_embedding(client: OpenAI, text: str, model: str, dimension: int) -> list:
    """调用 DashScope 获取文本的 embedding 向量"""
    response = client.embeddings.create(
        model=model,
        input=text,
        dimensions=dimension,
        encoding_format="float"
    )
    return response.data[0].embedding


def cosine_similarity(vec1: list, vec2: list) -> float:
    """计算两个向量的余弦相似度"""
    a = np.array(vec1, dtype=np.float32)
    b = np.array(vec2, dtype=np.float32)
    norm_a = np.linalg.norm(a)
    norm_b = np.linalg.norm(b)
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return float(np.dot(a, b) / (norm_a * norm_b))


def find_matching_process_nodes(graph: Graph, task_embedding: list, threshold: float = 0.8) -> list:
    """
    从 Neo4j 中加载所有 Merge/流程 节点的 embedding，
    与任务 embedding 做余弦相似度比较，返回超过阈值的节点。
    """
    query = """
        MATCH (p:Merge:流程)
        WHERE p.embedding IS NOT NULL
        RETURN id(p) AS node_id, p.name AS name, p.embedding AS embedding, p.source AS source
    """
    results = graph.run(query).data()

    matched = []
    for row in results:
        node_embedding = row.get('embedding')
        if not node_embedding:
            continue
        sim = cosine_similarity(task_embedding, node_embedding)
        if sim >= threshold:
            matched.append({
                'node_id': row['node_id'],
                'name': row['name'],
                'similarity': round(sim, 4),
                'source': row.get('source') or []
            })

    matched.sort(key=lambda x: x['similarity'], reverse=True)
    return matched


# ─────────────────────────────────────────────
# Step 3: 知识图谱查询
# ─────────────────────────────────────────────

# 模型/工具的节点类型标签
TOOL_MODEL_LABELS = ['通用模型', '光伏模型', '通用工具', '光伏工具']

def query_methods_for_process(graph: Graph, process_node_id: int) -> dict:
    tm_query = """
        MATCH (p:Merge:流程)-[:使用]->(tm:Merge)
        WHERE id(p) = $pid
        RETURN id(tm) AS node_id, labels(tm) AS labels, tm AS node
    """
    tm_results = graph.run(tm_query, pid=process_node_id).data()

    tools_models = []
    for row in tm_results:
        raw_labels = row.get('labels', [])
        label = next((l for l in raw_labels if l in TOOL_MODEL_LABELS), None)
        if label is None:
            continue

        node_props = dict(row['node'])
        node_props.pop('embedding', None)
        tm_id = row['node_id']

        # ── 提取公式-论文对 ──────────────────────
        raw_process = node_props.get('实现过程', '') or ''
        formulas = [f.strip() for f in raw_process.strip().split('\n') if f.strip()]
        source_list = node_props.get('source') or []
        if isinstance(source_list, str):
            source_list = [source_list]

        # 按索引一一对应，多出来的一方用 None 补齐
        max_len = max(len(formulas), len(source_list))
        formula_source_pairs = []
        for i in range(max_len):
            formula = formulas[i] if i < len(formulas) else None
            source = source_list[i] if i < len(source_list) else None
            formula_source_pairs.append({
                'formula': formula,
                'source': source
            })

        # 查询输入数据节点
        data_query = """
            MATCH (tm:Merge)-[:输入]->(d:Merge:数据)
            WHERE id(tm) = $tmid
            RETURN id(d) AS node_id, d AS node
        """
        data_results = graph.run(data_query, tmid=tm_id).data()
        data_nodes = []
        for drow in data_results:
            d_props = dict(drow['node'])
            d_props.pop('embedding', None)
            data_nodes.append({
                'node_id': drow['node_id'],
                'name': d_props.get('name', ''),
                'props': d_props
            })

        # 过滤掉不需要暴露给大模型的字段
        for key in ('embedding', 'source', 'ID', '实现过程'):
            node_props.pop(key, None)

        tools_models.append({
            'node_id': tm_id,
            'name': node_props.get('name', ''),
            'label': label,
            'props': node_props,
            'formula_source_pairs': formula_source_pairs,
            'data_nodes': data_nodes
        })

    return {'tools_models': tools_models}


# ─────────────────────────────────────────────
# Step 4: 大模型生成回答
# ─────────────────────────────────────────────
def build_method_prompt(user_query: str, task_keyword: str,
                        matched_processes: list, process_details: dict, paper_map) -> str:

    context_text = ""
    for proc in matched_processes:
        proc_id = proc['node_id']
        detail = process_details.get(proc_id, {})
        tools_models = detail.get('tools_models', [])

        for tm in tools_models:
            pairs = tm.get('formula_source_pairs', [])
            data_nodes = tm.get('data_nodes', [])
            data_names = [d['name'] for d in data_nodes]

            context_text += f"\n{'='*50}\n"
            context_text += f"【工具/模型名称】{tm['name']}\n"
            context_text += f"【所需输入数据】{', '.join(data_names) if data_names else '未记录'}\n"
            context_text += f"【公式与来源对应列表】\n"

            for pair in pairs:
                formula = pair['formula'] or '（公式未记录）'
                source_id = pair['source']
                paper_id = extract_paper_id(source_id) if source_id else None
                title = paper_map.get(paper_id, '（未找到论文标题）') if paper_id else '（来源未记录）'
                context_text += f"  - 论文：《{title}》\n"
                context_text += f"    公式：{formula}\n"

    prompt = f"""你是一个知识图谱问答助手，专注于区域光伏评估方法的查询。

用户问题：{user_query}
用户任务：{task_keyword}

以下是从知识图谱中检索到的数据，每条记录包含一篇论文和其对应的计算公式：
{context_text}

回答要求：
1. 你的任务是将上述公式归纳成若干方法，用"方法一、方法二..."编号输出，各方法并列无顺序之分。
2. 合并规则：如果多条记录的公式在数学含义上等价或高度相似（变量符号不同但表达相同物理意义），则合并为一个方法，段首写"根据《论文A》和《论文B》，"；如果公式含义不同，则分别列为独立方法，各自引用对应论文。合并后，每篇论文只能出现一次。
3. 论文标题必须使用原文，禁止翻译或改写，英文标题保持英文原样输出。
4. 每个方法的描述：先说计算逻辑和公式，再简要说明关键输入数据。
5. 用自然流畅的专业语言描述，不要出现原始格式符号。
6. 不要在结尾添加总结性语句。
7. 如果知识图谱中完全没有相关信息，如实告知用户。
8. 生成的回答请使用英文撰写。
请直接给出回答："""

    return prompt


def generate_answer(client: OpenAI, model: str, prompt: str,
                    temperature: float, max_tokens: int) -> str:
    """调用大模型生成最终回答"""
    completion = client.chat.completions.create(
        model=model,
        messages=[
            {'role': 'system', 'content': '你是一个专业的区域光伏评估方法问答助手。'},
            {'role': 'user', 'content': prompt}
        ],
        temperature=temperature,
        max_tokens=max_tokens,
        stream=False
    )
    return completion.choices[0].message.content.strip()

def extract_paper_id(source_item: str) -> str:
    parts = source_item.split('_')
    if len(parts) >= 2:
        return f"Paper_{parts[1]}"
    return None

def query_paper_titles(graph: Graph, matched_processes: list) -> dict:
    """从流程节点的 source 属性中提取论文ID，查询标题"""
    paper_map = {}
    for proc in matched_processes:
        for source_item in (proc.get('source') or []):
            paper_id = extract_paper_id(source_item)
            if paper_id and paper_id not in paper_map:
                result = graph.run(
                    "MATCH (p:论文) WHERE p.ID = $pid RETURN p.name AS title",
                    pid=paper_id
                ).data()
                paper_map[paper_id] = result[0]['title'] if result else "（未找到论文标题）"
    return paper_map
def filter_relevant_processes(client: OpenAI, model: str, task_keyword: str,
                               matched_processes: list, temperature: float) -> list:
    """
    让 LLM 从 embedding 匹配到的候选流程节点中，筛选出真正与用户任务相关的节点。
    返回过滤后的 matched_processes 子列表。
    """
    if not matched_processes:
        return []

    candidates = "\n".join([f"{i+1}. {p['name']}" for i, p in enumerate(matched_processes)])

    prompt = f"""你是一个严格的语义相关性判断助手。

用户任务：{task_keyword}

以下是候选的流程节点名称，请判断哪些与用户任务**直接相关**（即该流程是完成用户任务的必要步骤或核心方法）：
{candidates}

判断标准：
- 流程名称与用户任务描述的是同一件事，或者是完成该任务的直接子步骤 → 相关
- 流程名称只是同领域的其他任务，与用户任务没有直接关系 → 不相关

请只输出相关节点的编号，用英文逗号分隔，不要输出任何解释。
如果全部不相关，输出"无"。

例：1,3 或 2 或 无"""

    try:
        completion = client.chat.completions.create(
            model=model,
            messages=[
                {'role': 'system', 'content': '你是一个严格的语义相关性判断助手，只输出编号，不做任何解释。'},
                {'role': 'user', 'content': prompt}
            ],
            temperature=temperature,
            max_tokens=50,
            stream=False
        )
        response = completion.choices[0].message.content.strip()
        print(f"   LLM过滤结果（编号）: {response}")

        if response == "无":
            return []

        # 解析编号
        indices = [int(x.strip()) - 1 for x in response.split(',') if x.strip().isdigit()]
        filtered = [matched_processes[i] for i in indices if 0 <= i < len(matched_processes)]
        return filtered

    except Exception as e:
        print(f"⚠️  LLM过滤失败，回退使用全部候选节点: {e}")
        return matched_processes  # 失败时保底返回原列表
# ─────────────────────────────────────────────
# 主入口
# ─────────────────────────────────────────────

def main():
    # ！！！用户只需要修改这一行：输入查询问题 ！！！
    # USER_QUERY = "计算一个区域的建筑屋顶光伏年发电量潜力有哪些方法"
    USER_QUERY = "What are the methods for calculating the annual photovoltaic power generation potential of building rooftops in a region?"

    print("=" * 60)
    print("📋 基于知识图谱的方法型查询流水线")
    print("=" * 60)

    # ── 初始化配置 ──────────────────────────────
    config = get_config()

    # ── 初始化 LLM 客户端 ───────────────────────
    client = OpenAI(
        api_key=config.get('dashscope_api_key', ''),
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1"
    )
    extraction_model = config.get('extraction_model', 'qwen-turbo')
    embedding_model = config.get('embedding_model', 'text-embedding-v3')
    embedding_dimension = config.get('embedding_dimension', 1024)
    temperature = config.get('extraction_temperature', 0.1)
    max_tokens = config.get('extraction_max_tokens', 2000)

    SIMILARITY_THRESHOLD = 0.8

    # ── 初始化 Neo4j 连接 ───────────────────────
    graph = Graph(
        config.get('neo4j_uri', 'bolt://localhost:7687'),
        auth=(
            config.get('neo4j_user', 'neo4j'),
            config.get('neo4j_password', '')
        )
    )

    # ══════════════════════════════════════════
    # Step 1: 任务关键词提取
    # ══════════════════════════════════════════
    print("\n" + "=" * 50)
    print("🎯 Step 1: 任务关键词提取")
    print("=" * 50)

    try:
        task_keyword = extract_task_keyword(client, extraction_model, USER_QUERY, temperature)
    except Exception as e:
        print(f"❌ 任务提取失败: {e}")
        return

    print(f"✅ 提取到任务关键词: {task_keyword}")

    # ══════════════════════════════════════════
    # Step 2: Embedding 匹配流程节点
    # ══════════════════════════════════════════
    print("\n" + "=" * 50)
    print("🎯 Step 2: Embedding 相似性匹配流程节点")
    print("=" * 50)

    try:
        task_embedding = get_embedding(client, task_keyword, embedding_model, embedding_dimension)
    except Exception as e:
        print(f"❌ Embedding 生成失败: {e}")
        return

    matched_processes = find_matching_process_nodes(graph, task_embedding, threshold=SIMILARITY_THRESHOLD)

    if not matched_processes:
        print(f"❌ 未找到相似度 >= {SIMILARITY_THRESHOLD} 的流程节点，请尝试换个问法")
        return

    print(f"✅ 匹配到 {len(matched_processes)} 个流程节点:")
    for p in matched_processes:
        print(f"   - {p['name']}（相似度: {p['similarity']}）")
    # ↑↑↑ 新增结束 ↑↑↑
    matched_processes.sort(key=lambda x: len(x.get('source', [])), reverse=True)
    paper_map = query_paper_titles(graph, matched_processes)
    # ══════════════════════════════════════════
    # Step 3: 查询模型/工具/数据节点
    # ══════════════════════════════════════════
    print("\n" + "=" * 50)
    print("🎯 Step 3: 查询关联模型/工具/数据节点")
    print("=" * 50)

    process_details = {}
    for proc in matched_processes:
        detail = query_methods_for_process(graph, proc['node_id'])
        process_details[proc['node_id']] = detail

        tm_count = len(detail.get('tools_models', []))
        print(f"   流程「{proc['name']}」-> {tm_count} 个模型/工具")
        for tm in detail.get('tools_models', []):
            data_count = len(tm['data_nodes'])
            print(f"     [{tm['label']}] {tm['name']} -> {data_count} 个数据节点")

    # 补充查询模型节点的论文标题（paper_map目前只有流程节点的论文，模型节点的论文需要单独补充）
    for proc in matched_processes:
        detail = process_details.get(proc['node_id'], {})
        for tm in detail.get('tools_models', []):
            for pair in tm.get('formula_source_pairs', []):
                source_item = pair.get('source')
                if not source_item:
                    continue
                paper_id = extract_paper_id(source_item)
                if paper_id and paper_id not in paper_map:
                    result = graph.run(
                        "MATCH (p:论文) WHERE p.ID = $pid RETURN p.name AS title",
                        pid=paper_id
                    ).data()
                    paper_map[paper_id] = result[0]['title'] if result else "（未找到论文标题）"
    # ══════════════════════════════════════════
    # Step 4: 大模型生成回答
    # ══════════════════════════════════════════
    print("\n" + "=" * 50)
    print("🎯 Step 4: 大模型生成回答")
    print("=" * 50)

    prompt = build_method_prompt(USER_QUERY, task_keyword, matched_processes, process_details, paper_map)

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

    # 保存回答到文件
    os.makedirs("output", exist_ok=True)
    output_path = "output/method_answer.txt"
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(f"用户问题：{USER_QUERY}\n")
        f.write(f"任务关键词：{task_keyword}\n")
        f.write("=" * 60 + "\n")
        f.write(answer)
    print(f"\n📄 回答已保存至: {output_path}")


if __name__ == "__main__":
    main()