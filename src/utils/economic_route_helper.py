# src/utils/economic_route_helper.py
"""
经济参数硬路由助手（v1）

用途：在“目标参数 embedding 匹配”之前做一步前置路由——
当用户查询 / 目标关键词命中经济性触发词时，先把候选参数收窄成“经济参数子集”，
再在这个小集合里做 embedding，从而避免经济口语 query 漂进“派生效益 basin”被
carbon_reduction / salvage_ratio 等泛描述兜底捕获（第10轮归因的机制性根因）。

!!! 重要：本文件不改动 keyword_preprocessor.py，也不放在 prompt 里。
    真正的 embedding 匹配发生在 matcher（create_keyword_matcher().find_best_matches）。
    请在你的 matcher 里、做 embedding 之前接一行（见文件末尾【接线示例】）。

设计原则：
  - 只在“命中触发词 且 子集非空”时才收窄；否则原样返回全部候选，绝不误伤非经济题。
  - 子集 = 经济触发词命中后保留的目标输出型经济参数；用户输入型经济参数（电价/单位投资/
    折现率等）不作为“目标”候选，故不列入子集（它们只会作为条件参数被抽取，不参与目标 embedding）。
"""

from typing import Iterable, List, Union

# 经济性口语触发词（用户查询 / 目标关键词命中其一即触发路由）
ECONOMIC_TRIGGER_WORDS = [
    "成本", "造价", "回本", "回收", "收益", "回报", "度电成本", "每度电", "一度电",
    "划算", "合算", "赚", "亏", "盈利", "亏损", "净利", "剩多少", "折到", "摊到", 
    "净现值", "NPV", "内部收益率", "IRR", "投资回报", "值不值得", "可行性",
    "lcoe", "levelized",
]

# 路由目标：经济参数子集（仅“目标输出型”经济参数，键须与知识图谱 parameter_key 一致）
ECONOMIC_TARGET_KEYS = {
    "levelized_cost_of_energy",      # 平准化度电成本
    "is_economically_feasible",      # 经济可行性
    "net_present_value",             # 净现值
    "net_present_value_payback_year",# 折现回收期
    "internal_rate_of_return",       # 内部收益率
    "static_payback_year",           # 静态投资回收期
    "replacement_costs",             # 更换成本（经济性）
}


def _norm(x) -> str:
    return str(x).strip().lower()


def is_economic_query(*texts: str) -> bool:
    """命中任一经济触发词即判为经济类查询（大小写不敏感）。"""
    blob = " ".join(t for t in texts if t).lower()
    return any(w.lower() in blob for w in ECONOMIC_TRIGGER_WORDS)


def _key_of(item) -> Union[str, None]:
    """候选可能是 str 参数名，也可能是含 parameter_key/name 的 dict。"""
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        for k in ("parameter_key", "name", "param_name", "key"):
            if isinstance(item.get(k), str):
                return item[k]
    return None


def route_economic_subset(
    candidate_params: Iterable,
    *query_texts: str,
    trigger: bool = None,
    min_subset: int = 2,
) -> List:
    """
    命中经济触发词时，把候选参数收窄为“经济子集 ∩ 候选”；否则返回全部候选。

    参数：
      candidate_params : embedding 匹配前的全部候选参数（str 名 或 dict 均可）。
      query_texts      : 一个或多个文本，通常传 (用户原始查询, LLM给出的target keyword)。
      trigger          : 显式覆盖是否触发（默认 None=自动判定）。
      min_subset       : 收窄后子集 < 该值时放弃路由（防候选里经济参数太少反而出错）。

    返回：
      触发成功 -> 收窄后的候选子集；否则 -> list(candidate_params) 原样。
    """
    cand = list(candidate_params)
    hit = is_economic_query(*query_texts) if trigger is None else bool(trigger)
    if not hit:
        return cand
    subset = [c for c in cand if (_key_of(c) or "") in ECONOMIC_TARGET_KEYS]
    if len(subset) < min_subset:
        # 候选里经济参数太少，强行收窄反而危险，退回全集
        return cand
    return subset
