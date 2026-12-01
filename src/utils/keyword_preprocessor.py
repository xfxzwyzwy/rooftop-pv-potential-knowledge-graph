# src/utils/keyword_preprocessor.py
"""
关键词值预处理器（v4）
职责：将 LLM 提取出的带单位原始字符串，标准化为参数规范表所定义的目标单位的纯数值字符串。
      字符串类型的值（地名、组件型号等）原样保留。

v4 修改：
  [新增E] 组件数量参数 number_of_panels 支持“块”“片”后缀清理，不进行数值换算。
  [新增F] 补充 kWh/m² 的中文表达“千瓦时每平方米”。
  [新增G] 补充单位投资及单位运维的中文口语表达“元每瓦”“元一瓦”。
  [新增H] functional_zone_type 增加有限、明确的功能区名称映射。
  保留既有年份剥离、中文量级展开、各物理量独立换算及未知单位保护逻辑。
v2 改动清单（在 v1 基础上仅新增/修改，不改变既有正确路径）：
  [新增A] 中文量级词展开：紧贴数字后的 亿/千万/百万/十万/万 直接乘进数字
          （解决 "1.2亿千瓦时"->1.2、"100万元"->100 这类量级丢失）。
  [新增B] 金额类换算规则：元/kWh、元/W、元/(W·年)（解决 "6分/度"、"3元/瓦"、"3000元/千瓦"）。
  [修改C] 单位别名归一 _norm_unit：查表前把 m2变体/㎡/平方米、kWh/m2变体、度 等归一到 ASCII key。
  [修改D] 加载规范表时剔除零宽字符，避免单位 key 被隐藏字符污染。
"""

import re
from pathlib import Path
from typing import Union

import openpyxl

PARAM_SPEC_PATH = Path(__file__).parent.parent.parent / "data" / "basic" / "参数规范表.xlsx"

# 目标单位: m2
_TO_M2 = [
    (r'平方公里', 1_000_000), (r'平方千米', 1_000_000), (r'km²', 1_000_000),
    (r'km\^2', 1_000_000), (r'公顷', 10_000), (r'亩', 666.6667),
    (r'平方米', 1), (r'm²', 1), (r'm\^2', 1), (r'm2', 1),
]
# 目标单位: m
_TO_M = [
    (r'毫米', 0.001), (r'mm', 0.001), (r'厘米', 0.01), (r'cm', 0.01),
    (r'千米', 1000), (r'公里', 1000), (r'km', 1000), (r'米', 1), (r'm', 1),
]
# 目标单位: W
_TO_W = [
    (r'GW(?![A-Za-z])', 1_000_000_000),
    (r'MW(?![A-Za-z])', 1_000_000),
    (r'kW(?![A-Za-z])', 1_000),
    (r'W(?![A-Za-z])', 1),
    (r'吉瓦(?!时)', 1_000_000_000),
    (r'兆瓦(?!时)', 1_000_000),
    (r'千瓦(?!时)', 1_000),
    (r'瓦(?!时)', 1),
]

# 目标单位: kW
_TO_KW = [
    (r'GW(?![A-Za-z])', 1_000_000),
    (r'MW(?![A-Za-z])', 1_000),
    (r'kW(?![A-Za-z])', 1),
    (r'W(?![A-Za-z])', 0.001),
    (r'吉瓦(?!时)', 1_000_000),
    (r'兆瓦(?!时)', 1_000),
    (r'千瓦(?!时)', 1),
    (r'瓦(?!时)', 0.001),
]
# 目标单位: kWh/m2
_TO_KWH_M2 = [
    (r'kWh/m²', 1), (r'kWh/m2', 1), (r'kWh/平方米', 1), (r'度每平方米', 1),
    (r'度/平方米', 1), (r'kwh/m²', 1), (r'kwh/m2', 1), (r'kwh/平方米', 1),
    (r'千瓦时每平方米', 1), (r'千瓦时每平米', 1),
    (r'千瓦时/平方米', 1), (r'千瓦时/平米', 1),
]
# 目标单位: kWh
_TO_KWH = [
    (r'GWh(?![A-Za-z])', 1_000_000),
    (r'MWh(?![A-Za-z])', 1_000),
    (r'kWh(?![A-Za-z])', 1),
    (r'吉瓦时', 1_000_000),
    (r'兆瓦时', 1_000),
    (r'千瓦时', 1),
    (r'度', 1),
]
# 目标单位: h
_TO_H = [(r'小时', 1), (r'h', 1)]
# 目标单位: 角度
_TO_DEG = [(r'度', 1), (r'°', 1)]

# [新增B] 元/kWh（电价）
_TO_YUAN_PER_KWH = [
    (r'元/度', 1), (r'元/kWh', 1), (r'元/千瓦时', 1),
    (r'分/度', 0.01), (r'分/kWh', 0.01), (r'分/千瓦时', 0.01),
    (r'元/MWh', 0.001),
]
# [新增B] 元/W（单位投资）
_TO_YUAN_PER_W = [
    # 与目标单位元/W等价的中文表达
    (r'元每瓦', 1), (r'元一瓦', 1), (r'元/每瓦', 1),
    (r'元/瓦', 1), (r'元/W', 1),
    (r'分每瓦', 0.01), (r'分一瓦', 0.01), (r'分/瓦', 0.01),
    # 元/kW 转换为元/W
    (r'元/千瓦', 0.001), (r'元每千瓦', 0.001), (r'元一千瓦', 0.001),
    (r'元/kW', 0.001),
]
# [新增B] 元/(W·年)（单位年运维）
_TO_YUAN_PER_W_YEAR = [
    # 按当前测试口径，用户省略“每年”时仍按元/(W·年)的数值单位处理
    (r'元每瓦', 1), (r'元一瓦', 1), (r'元/每瓦', 1),
    (r'元/瓦', 1), (r'元/W', 1),
    (r'分每瓦', 0.01), (r'分一瓦', 0.01), (r'分/瓦', 0.01),
    (r'元/千瓦', 0.001), (r'元每千瓦', 0.001), (r'元一千瓦', 0.001),
    (r'元/kW', 0.001),
]
# 目标单位: 年
_TO_YEAR = [(r'年', 1)]

# ============================================================
# [v3 新增] 年份剥离（解决 Q004）
#   year 类参数在规范表里若被写成字符串单位，normalize_value 会走
#   透传分支，"2026年" 原样保留 -> 与标准答案 "2026" 不一致。
#   在字符串透传分支之前剥离年份后缀即可。
#   注：组件宽单位问题（Q029）已在测试集数据侧改为 1.303m 修复，
#       预处理层不再保留数值合理性护栏，避免与数据修复口径重复。
# ============================================================

_YEAR_KEY_RE = re.compile(r'(^|_)year($|_)', re.I)
_YEAR_VALUE_RE = re.compile(r'^\s*((?:19|20)\d{2})\s*年?\s*$')

# 单位 key -> 规则列表；key 一律 ASCII 小写，查表前用 _norm_unit 归一
_UNIT_RULES: dict[str, list] = {
    "m2": _TO_M2, "m": _TO_M, "w": _TO_W, "kw": _TO_KW,
    "kwh/m2": _TO_KWH_M2, "kwh": _TO_KWH, "h": _TO_H,
    "度 (°)": _TO_DEG, "°": _TO_DEG,
    "元/kwh": _TO_YUAN_PER_KWH,        # 新增
    "元/w": _TO_YUAN_PER_W,            # 新增
    "元/(w·年)": _TO_YUAN_PER_W_YEAR,  # 新增
    "年": _TO_YEAR,                    # 新增
}

# [修改C] 单位别名归一表
_UNIT_ALIASES = {
    "m²": "m2", "㎡": "m2", "平方米": "m2", "m^2": "m2",
    "kwh/m²": "kwh/m2", "kwh/平方米": "kwh/m2", "w/m²": "w/m2",
    "度": "度 (°)",
}


def _norm_unit(unit: str) -> str:
    u = unit.replace("\u200b", "").strip().lower()
    return _UNIT_ALIASES.get(u, u)


_STRING_UNIT_KEYWORDS = {"字符串"}
_DECIMAL_UNIT_KEYWORDS = {"小数"}


def _load_param_unit_map(excel_path: Union[str, Path]) -> dict[str, str]:
    wb = openpyxl.load_workbook(excel_path, read_only=True)
    ws = wb.active
    result = {}
    for i, row in enumerate(ws.iter_rows(values_only=True)):
        if i == 0:
            continue
        param_name, unit = row[0], row[1]
        if param_name:
            clean = str(unit).replace("\u200b", "").strip() if unit is not None else ""
            result[str(param_name).replace("\u200b", "").strip()] = clean
    return result


try:
    _PARAM_UNIT_MAP: dict[str, str] = _load_param_unit_map(PARAM_SPEC_PATH)
    print(f"[keyword_preprocessor] 已从 {PARAM_SPEC_PATH.name} 加载 {len(_PARAM_UNIT_MAP)} 个参数定义。")
except FileNotFoundError:
    print(f"[keyword_preprocessor warn] 参数规范表未找到: {PARAM_SPEC_PATH}，使用纯数字提取兜底。")
    _PARAM_UNIT_MAP = {}


def _get_conversion_rules(target_unit: str) -> list:
    return _UNIT_RULES.get(_norm_unit(target_unit), [])


# [新增A] 中文量级词
_MAGNITUDE_MAP = {"万亿": 1e12, "亿": 1e8, "千万": 1e7, "百万": 1e6, "十万": 1e5, "万": 1e4}
_MAG_RE = re.compile(r'(\d+(?:\.\d+)?)\s*(万亿|千万|百万|十万|亿|万)')


def _expand_magnitude(text: str) -> str:
    def _repl(m: re.Match) -> str:
        num = float(m.group(1))
        val = num * _MAGNITUDE_MAP[m.group(2)]
        if val == int(val):
            return str(int(val))
        return f'{val:.10g}'
    return _MAG_RE.sub(_repl, text)


def _try_extract_number(value: str) -> Union[float, None]:
    m = re.search(r'[-+]?\d+(?:\.\d+)?', value)
    return float(m.group()) if m else None


def _format_number(num: float) -> str:
    if num == int(num):
        return str(int(num))
    return f'{num:.10g}'


# 功能区类型的有限标准化映射。
# 仅处理明确约定的类别名称，不推断“厂房”等未纳入标准类别的表达。
_FUNCTIONAL_ZONE_MAPPING = {
    "住宅建筑": "住宅",
    "工业建筑": "工业",
    "商业建筑": "商业",
    "工商业建筑": "工商业",
}


def normalize_value(key: str, raw_value: str) -> str:
    if not isinstance(raw_value, str):
        return raw_value

    stripped = raw_value.strip()
    target_unit: str = _PARAM_UNIT_MAP.get(key, "")

    # (0) [v3] 年份型参数优先剥离"年"字，早于字符串透传分支，
    #     避免规范表把 year 的单位写成字符串时残留 "2026年"（Q004）
    if _YEAR_KEY_RE.search(str(key)):
        ym = _YEAR_VALUE_RE.match(stripped)
        if ym:
            print(f"  [预处理-年份] {key}: '{raw_value}' -> '{ym.group(1)}' (剥离年份后缀)")
            return ym.group(1)

    # (1) [v4] 功能区类别标准化：必须放在字符串透传之前。
    # 只映射测试口径和参数规范中明确约定的类别，不做开放式语义推断。
    if key == "functional_zone_type":
        return _FUNCTIONAL_ZONE_MAPPING.get(stripped, stripped)

    # (1.1) [v4] 组件数量只清理明确的数量后缀，不进行单位换算。
    # 例如“30000块”->“30000”，“25000片”->“25000”。
    if key == "number_of_panels":
        count_match = re.fullmatch(
            r"\s*([-+]?\d+(?:\.\d+)?)\s*(?:块|片)\s*",
            stripped
        )
        if count_match:
            result = _format_number(float(count_match.group(1)))
            print(f"  [预处理-数量] {key}: '{raw_value}' -> '{result}' (清理数量后缀)")
            return result

    # (2) 字符串类型直接透传
    if any(kw in target_unit for kw in _STRING_UNIT_KEYWORDS):
        return stripped

    # (2.5) [新增A] 非字符串先展开中文量级词
    expanded = _expand_magnitude(stripped)
    if expanded != stripped:
        print(f"  [预处理-量级] {key}: '{raw_value}' -> 展开为 '{expanded}'")
    stripped = expanded

    # (3) 百分比 / 小数
    is_decimal_type = any(kw in target_unit for kw in _DECIMAL_UNIT_KEYWORDS)
    if stripped.endswith('%') or is_decimal_type:
        if stripped.endswith('%'):
            num = _try_extract_number(stripped)
            if num is not None:
                result = _format_number(num / 100)
                print(f"  [预处理] {key}: '{raw_value}' -> '{result}' (/100, 目标:小数)")
                return result
        return stripped

    # (4) 目标单位换算
    rules = _get_conversion_rules(target_unit)
    if rules:
        hit = [(pattern, factor) for pattern, factor in rules
               if re.search(pattern, stripped, re.IGNORECASE)]
        if hit:
            num = _try_extract_number(stripped)
            if num is not None:
                factor = hit[0][1]
                result = _format_number(num * factor)
                print(f"  [预处理] {key}: '{raw_value}' -> '{result}' (*{factor}, 目标:{target_unit})")
                return result

    # # (4) 通用兜底
    # _FALLBACK_RULES = _TO_KWH_M2 + _TO_W + _TO_M2 + _TO_M
    # hit = [(pattern, factor) for pattern, factor in _FALLBACK_RULES
    #        if re.search(pattern, stripped, re.IGNORECASE)]
    # if hit:
    #     num = _try_extract_number(stripped)
    #     if num is not None:
    #         factor = hit[0][1]
    #         result = _format_number(num * factor)
    #         print(f"  [预处理-warn兜底] {key}: '{raw_value}' -> '{result}' (目标'{target_unit}'无规则,通用*{factor})")
    #         return result
    # (6) 仅提取纯数值；遇到未知单位时保留原始表达，避免数量级错误
    num = _try_extract_number(stripped)

    if num is not None:
        digits_only = re.sub(r'[-+.\d\s]', '', stripped)

        if digits_only:
            print(
                f"  [预处理-error] {key}: '{raw_value}' "
                f"含无法识别或不匹配目标单位'{target_unit}'的单位"
                f"'{digits_only}'，保留原始值，不进行错误换算。"
            )
            return stripped

        return _format_number(num)
    # # (5) 提取数字
    # num = _try_extract_number(stripped)
    # if num is not None:
    #     digits_only = re.sub(r'[-+.\d\s]', '', stripped)
    #     if digits_only:
    #         print(f"  [预处理-warn] {key}: '{raw_value}' 含未知单位 '{digits_only}'，仅提取数值")
    #     return _format_number(num)

    # (7) 纯字符串
    return stripped


def normalize_keyword_map(keyword_map: dict) -> dict:
    if not keyword_map:
        return keyword_map
    return {key: normalize_value(key, value) for key, value in keyword_map.items()}
if __name__ == "__main__":
    result=normalize_value(
        "pv_module_model",
        "Tiger Neo 54HL4M-BDV"
    )

    print(result)