# src/utils/keyword_preprocessor.py
"""
关键词值预处理器
职责：将 LLM 提取出的带单位原始字符串，标准化为参数规范表所定义的目标单位的纯数值字符串。
      字符串类型的值（地名、组件型号等）原样保留。

改动说明（vs 旧版）：
  - 不再硬编码每个参数的规则，而是从 Excel 参数规范表动态加载 param → 目标单位 的映射。
  - 根据目标单位自动选择换算路径，解决了旧版 installed_capacity (kW) 被错误换算到 W 的问题。
  - Excel 路径通过 PARAM_SPEC_PATH 常量配置，方便修改。
"""

import re
from pathlib import Path
from typing import Union

import openpyxl

# ─────────────────────────────────────────────
# 配置：参数规范表路径（修改此处即可更换 Excel 文件）
# ─────────────────────────────────────────────
PARAM_SPEC_PATH = Path(__file__).parent.parent.parent  / "data" / "basic" /"参数规范表.xlsx"

# ─────────────────────────────────────────────
# 换算规则库（按目标单位分组）
# 格式：(正则模式, 换算系数)
# 顺序重要：更长/更具体的模式放前面，防止短模式先命中
# ─────────────────────────────────────────────

# 目标单位: m²
_TO_M2 = [
    (r'平方公里',   1_000_000),
    (r'平方千米',   1_000_000),
    (r'km²',        1_000_000),
    (r'km\^2',      1_000_000),
    (r'公顷',       10_000),
    (r'亩',         666.6667),
    (r'平方米',     1),
    (r'm²',         1),
    (r'm\^2',       1),
    (r'm2',         1),
]

# 目标单位: m
_TO_M = [
    (r'毫米',  0.001),
    (r'mm',    0.001),
    (r'厘米',  0.01),
    (r'cm',    0.01),
    (r'千米',  1000),
    (r'公里',  1000),
    (r'km',    1000),
    (r'米',    1),
    (r'm',     1),
]

# 目标单位: W（光伏组件额定功率等）
_TO_W = [
    (r'GW',  1_000_000_000),
    (r'MW',  1_000_000),
    (r'kW',  1_000),
    (r'KW',  1_000),
    (r'W',   1),
]

# 目标单位: kW（装机容量）
_TO_KW = [
    (r'GW',  1_000_000),
    (r'MW',  1_000),
    (r'kW',  1),
    (r'KW',  1),
    (r'W',   0.001),
]

# 目标单位: kWh/m²（辐射量，数值不变，只剥离单位文字）
_TO_KWH_M2 = [
    (r'kWh/m²',     1),
    (r'kWh/m2',     1),
    (r'kWh/平方米', 1),
    (r'度每平方米', 1),
    (r'度/平方米',  1),
    (r'kwh/m²',     1),
    (r'kwh/m2',     1),
    (r'kwh/平方米', 1),
    (r'千瓦时每平米', 1),
    (r'千瓦时/平方米', 1),
]

# 目标单位: kWh（电量，只剥离单位）
_TO_KWH = [
    (r'kWh', 1),
    (r'kwh', 1),
    (r'千瓦时', 1),
    (r'度',   1),
]

# 目标单位: h（小时）
_TO_H = [
    (r'小时', 1),
    (r'h',    1),
]

# 目标单位: °（角度）
_TO_DEG = [
    (r'度',  1),
    (r'°',   1),
]

# ─────────────────────────────────────────────
# 单位标识符 → 换算规则列表 的映射
# Excel 中"参数单位"列的典型值 → 对应规则
# ─────────────────────────────────────────────
_UNIT_RULES: dict[str, list] = {
    "m2":        _TO_M2,
    "m":         _TO_M,
    "w":         _TO_W,
    "kw":        _TO_KW,
    "kwh/m2":    _TO_KWH_M2,
    "kwh":       _TO_KWH,
    "h":         _TO_H,
    "度 (°)":    _TO_DEG,
    "°":         _TO_DEG,
}

# ─────────────────────────────────────────────
# 单位类型分类（用于判断参数是"字符串型"还是"数值型"）
# ─────────────────────────────────────────────
_STRING_UNIT_KEYWORDS = {"字符串"}
_DECIMAL_UNIT_KEYWORDS = {"小数"}


def _load_param_unit_map(excel_path: Union[str, Path]) -> dict[str, str]:
    """
    从 Excel 参数规范表加载 {参数名: 目标单位} 映射。
    读取第一个 Sheet，第1列=参数名，第2列=参数单位，跳过表头行。
    """
    wb = openpyxl.load_workbook(excel_path, read_only=True)
    ws = wb.active
    result = {}
    for i, row in enumerate(ws.iter_rows(values_only=True)):
        if i == 0:  # 跳过表头
            continue
        param_name, unit = row[0], row[1]
        if param_name:
            result[str(param_name).strip()] = str(unit).strip() if unit is not None else ""
    return result


# 模块加载时读取一次，后续复用
try:
    _PARAM_UNIT_MAP: dict[str, str] = _load_param_unit_map(PARAM_SPEC_PATH)
    print(f"[keyword_preprocessor] 已从 {PARAM_SPEC_PATH.name} 加载 {len(_PARAM_UNIT_MAP)} 个参数定义。")
except FileNotFoundError:
    print(f"[keyword_preprocessor ⚠] 参数规范表未找到: {PARAM_SPEC_PATH}，将使用纯数字提取兜底逻辑。")
    _PARAM_UNIT_MAP = {}


def _get_conversion_rules(target_unit: str) -> list:
    """根据目标单位字符串，返回对应的换算规则列表。未知单位返回空列表。"""
    key = target_unit.lower().strip()
    return _UNIT_RULES.get(key, [])


def _try_extract_number(value: str) -> Union[float, None]:
    """从字符串中提取第一个数字（整数或小数），失败返回 None。"""
    m = re.search(r'[-+]?\d+(?:\.\d+)?', value)
    return float(m.group()) if m else None


def _format_number(num: float) -> str:
    """
    整数结果 → 不带小数点；小数结果 → 保留精度（去尾零，不用科学计数法）。
    """
    if num == int(num):
        return str(int(num))
    return f'{num:.10g}'


def normalize_value(key: str, raw_value: str) -> str:
    """
    对单个关键词值做标准化。

    规则优先级：
    1. 非字符串 → 原样返回
    2. 参数属于字符串类型（查规范表）→ 原样返回
    3. 百分比（末尾 %）→ ÷100 转小数；若规范表定义为"小数"类型也走此路径
    4. 参数有目标单位规则 → 匹配规则换算，返回纯数值
    5. 无规则但能提取数字 → 返回纯数值（含警告）
    6. 纯字符串（地名、型号）→ 原样返回
    """
    if not isinstance(raw_value, str):
        return raw_value

    stripped = raw_value.strip()

    # 查询该参数的目标单位
    target_unit: str = _PARAM_UNIT_MAP.get(key, "")

    # ① 字符串类型参数直接透传
    if any(kw in target_unit for kw in _STRING_UNIT_KEYWORDS):
        return stripped

    # ② 百分比 / 小数类型参数
    is_decimal_type = any(kw in target_unit for kw in _DECIMAL_UNIT_KEYWORDS)
    if stripped.endswith('%') or is_decimal_type:
        if stripped.endswith('%'):
            num = _try_extract_number(stripped)
            if num is not None:
                result = _format_number(num / 100)
                print(f"  [预处理] {key}: '{raw_value}' → '{result}' (÷100, 目标:小数)")
                return result
        return stripped

    # ③ 根据目标单位选换算规则
    rules = _get_conversion_rules(target_unit)
    if rules:
        for pattern, factor in rules:
            if re.search(pattern, stripped, re.IGNORECASE):
                num = _try_extract_number(stripped)
                if num is not None:
                    converted = num * factor
                    result = _format_number(converted)
                    print(f"  [预处理] {key}: '{raw_value}' → '{result}' (×{factor}, 目标:{target_unit})")
                    return result

    # ④ 没有匹配的单位规则，尝试通用规则（按旧逻辑兜底，仅面积/功率/辐射量）
    _FALLBACK_RULES = _TO_KWH_M2 + _TO_W + _TO_M2 + _TO_M
    for pattern, factor in _FALLBACK_RULES:
        if re.search(pattern, stripped, re.IGNORECASE):
            num = _try_extract_number(stripped)
            if num is not None:
                converted = num * factor
                result = _format_number(converted)
                print(f"  [预处理⚠兜底] {key}: '{raw_value}' → '{result}' (目标单位'{target_unit}'无规则，匹配到通用规则×{factor})")
                return result

    # ⑤ 能提取数字但单位未识别
    num = _try_extract_number(stripped)
    if num is not None:
        digits_only = re.sub(r'[-+.\d\s]', '', stripped)
        if digits_only:
            print(f"  [预处理⚠] {key}: '{raw_value}' 含未知单位 '{digits_only}'，仅提取数值")
        return _format_number(num)

    # ⑥ 纯字符串
    return stripped


def normalize_keyword_map(keyword_map: dict) -> dict:
    """
    对整个 condition_keyword_map 做批量标准化。
    返回新字典，原字典不修改。
    """
    if not keyword_map:
        return keyword_map
    return {key: normalize_value(key, value) for key, value in keyword_map.items()}
