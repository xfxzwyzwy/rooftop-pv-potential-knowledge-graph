#!/usr/bin/env python3
"""
将光伏发电潜力查询日志 (txt) 自动转换为 PNG 流程图。

作为 utils 模块调用：
    from utils.txt_to_flowchart import convert
    convert(input_path="xxx.txt", output_path="xxx.png")

独立运行（调试用）：
    python txt_to_flowchart.py

依赖：playwright（pip install playwright && playwright install chromium）
      或 wkhtmltoimage（https://wkhtmltopdf.org/downloads.html）
"""

import re
import ast
import sys
import os
import json
import tempfile
from collections import OrderedDict


# ============================================================
# 1. 解析 txt 日志
# ============================================================

def safe_eval(s):
    """安全解析 Python 字面量字符串（含 None / tuple / dict）。"""
    try:
        return ast.literal_eval(s.strip())
    except Exception:
        try:
            return json.loads(s.strip())
        except Exception:
            return s.strip()


def parse_log(filepath):
    """
    解析日志文件，支持新格式：
        📂 [路径 N] ---...---
        步骤 M: func_name
            📥 输入: {...}
            📤 输出: ...
    同时兼容旧格式：
        --- 路径 N ---
        [成功] 函数: ... / 输入: ... / 输出: ...
    """
    with open(filepath, "r", encoding="utf-8") as f:
        text = f.read()

    # ── 修复①：头部字段正则适配新格式 ──
    query = ""
    confirm_node = ""
    m = re.search(r'【用户查询】[：:]\s*(.+)', text)
    if m:
        query = m.group(1).strip()
    m = re.search(r'【计算目标】[：:]\s*(\S+)', text)
    if m:
        confirm_node = m.group(1).strip()

    calls = []

    # ── 修复②：路径标记正则适配新格式 📂 [路径 N] ──
    new_path_marker = re.compile(r'📂\s*\[路径\s*(\d+)\]')
    new_markers = [(mm.start(), int(mm.group(1))) for mm in new_path_marker.finditer(text)]

    if new_markers:
        # ── 修复③：步骤解析正则适配新格式（步骤 N: func / 📥 输入: / 📤 输出:）──
        step_pattern = re.compile(
            r'步骤\s*\d+:\s*(\S+)[ \t]*\n'     # 步骤 N: funcname
            r'[ \t]*📥\s*输入:\s*(.+?)\n'       # 📥 输入: {...}
            r'[ \t]*📤\s*输出:\s*(.+)',          # 📤 输出: value
        )
        for mm in step_pattern.finditer(text):
            call_pos = mm.start()
            pi = None
            for marker_pos, marker_idx in new_markers:
                if marker_pos < call_pos:
                    pi = marker_idx
            func_name  = mm.group(1).strip()
            input_str  = mm.group(2).strip()
            output_str = mm.group(3).strip()
            calls.append({
                "status":     "成功",
                "function":   func_name,
                "input":      safe_eval(input_str),
                "output":     safe_eval(output_str),
                "input_raw":  input_str,
                "output_raw": output_str,
                "path_index": pi,
                "path_num":   pi,
            })
    else:
        # 兼容旧格式：--- 路径 N --- / [成功] 函数: ...
        old_path_marker = re.compile(r'---\s*路径\s*(\d+)\s*---')
        old_markers = [(mm.start(), int(mm.group(1))) for mm in old_path_marker.finditer(text)]

        call_pattern = re.compile(
            r'\[(成功|失败)\]\s*函数:\s*(.+)\n\s*输入:\s*(.+)\n'
            r'\s*(?:输出:\s*(.+)|错误:\s*(.+))'
        )
        for mm in call_pattern.finditer(text):
            call_pos = mm.start()
            pi = None
            for marker_pos, marker_idx in old_markers:
                if marker_pos < call_pos:
                    pi = marker_idx
            status     = mm.group(1).strip()
            func_name  = mm.group(2).strip()
            input_str  = mm.group(3).strip()
            output_str = mm.group(4).strip() if mm.group(4) else ""
            error_str  = mm.group(5).strip() if mm.group(5) else ""
            calls.append({
                "status":     status,
                "function":   func_name,
                "input":      safe_eval(input_str),
                "output":     safe_eval(output_str) if output_str else error_str,
                "input_raw":  input_str,
                "output_raw": output_str or error_str,
                "path_index": pi,
                "path_num":   pi,
            })

    return {
        "query":        query,
        "confirm_node": confirm_node,
        "calls":        calls,
    }


# ============================================================
# 2. 拆分路径
# ============================================================

# ── 修复⑤：TERMINAL_FUNCS 更新为日志中实际出现的终止函数名 ──
# TERMINAL_FUNCS = {
#     "calculate_carbon_reduction_based_on_annual_electricity_generation",
#     "calculate_annual_electricity_generation_from_usable_area",
#     "calculate_annual_electricity_generation_based_on_installed_capacity",
# }


def split_into_paths(calls):
    """按 path_index 分组；无标记时按终止函数切割。"""
    has_path_index = any(c.get("path_index") is not None for c in calls)

    if has_path_index:
        path_dict = OrderedDict()
        for call in calls:
            pi = call.get("path_index")
            if pi not in path_dict:
                path_dict[pi] = []
            path_dict[pi].append(call)
        return list(path_dict.values())
    else:
        paths, current = [], []
        for call in calls:
            current.append(call)
            # if call["function"] in TERMINAL_FUNCS:
            #     paths.append(current)
            #     current = []
        if current:
            paths.append(current)
        return paths


# ============================================================
# 3. 函数显示名称 & 值格式化
# ============================================================

# ── 修复④：补全日志中实际出现的所有函数名 ──
FUNC_DISPLAY = {
    # 数据查询类
    "query_emission_factor_from_excel":
        "碳排放因子查询",
    "query_pv_module_parameters":
        "光伏组件参数查询",
    "query_annual_solar_irradiance_on_optimal_tilted_surface_from_json":
        "从年景公报中辐照查询",
    "query_optimal_tilt_angle_and_annual_solar_irradiance_on_optimal_tilted_surface_from_gsa":
        "从GSA中查询最佳倾斜角和辐照查询",
    "query_total_building_roof_area":
        "屋顶总面积查询",
    "query_annual_effective_hours":
        "年有效利用小时数查询",
    # 辐照模型类
    "calculate_optimal_tilt_angle_and_annual_solar_irradiance_using_liujordan_model":
        "Liu-Jordan 辐射模型",
    "calculate_optimal_tilt_angle_and_annual_solar_irradiance_using_hay_model":
        "Hay 辐射模型",
    # 面积与装机类
    "calculate_usable_roof_area_based_on_utilization_factor":
        "可用屋顶面积计算",
    "calculate_pv_module_area_from_dimensions":   # ← 新增
        "光伏组件面积计算 (长宽相乘)",
    "calculate_pv_module_area_from_efficiency":
        "光伏组件面积计算 (功率效率推算)",
    "calculate_optimal_tilt_angle_based_on_empirical_formula":
        "最佳倾角计算 (经验公式)",
    "calculate_installable_pv_panel_area":        # ← 新增
        "可安装光伏板面积计算",
    "calculate_installed_capacity_from_usable_area":
        "装机容量计算 (可用屋顶面积×年有效利用小时数)",
    "calculate_installed_capacity_from_installable_area":
        "装机容量计算 (可安装光伏板面积×年有效利用小时数)",
    # 发电量类
    "calculate_annual_electricity_generation_from_usable_area":
        "年发电量计算 (可用屋顶面积×辐照)",
    "calculate_annual_electricity_generation_from_installable_area":
        "年发电量计算 (可安装光伏板面积×辐照)",
    "calculate_annual_electricity_generation_based_on_installed_capacity":
        "年发电量计算 (装机容量法)",
    # 减碳量
    "calculate_carbon_reduction_based_on_annual_electricity_generation":
        "减碳量计算",
}

FUNC_SHORT = {
    "query_annual_solar_irradiance_on_optimal_tilted_surface_from_json": "JSON 数据源",
    "query_annual_solar_irradiance_on_optimal_tilted_surface_from_gsa":  "GSA 数据源",
    "calculate_optimal_tilt_angle_and_annual_solar_irradiance_using_liujordan_model": "Liu-Jordan 模型",
    "calculate_optimal_tilt_angle_and_annual_solar_irradiance_using_hay_model":       "Hay 模型",
    "calculate_installed_capacity_from_usable_area":                                  "装机容量计算",
    "calculate_installed_capacity_from_installable_area":                             "可安装光伏板面积",
    "calculate_annual_electricity_generation_from_usable_area":                       "可用屋顶面积×辐照法",
    "calculate_annual_electricity_generation_from_installable_area":                  "可安装光伏板面积×辐照法",
    "calculate_annual_electricity_generation_based_on_installed_capacity":            "装机容量法",
    "calculate_carbon_reduction_based_on_annual_electricity_generation":              "减碳量计算",
}


def fmt_number(n, unit=""):
    """格式化大数字（亿/万），并附上单位。"""
    if not isinstance(n, (int, float)):
        return str(n)
    abs_n = abs(n)
    if abs_n >= 1e8:
        return f"{n/1e8:,.2f} 亿{unit}"
    if abs_n >= 1e4:
        return f"{n/1e4:,.2f} 万{unit}"
    return f"{n:,.2f}{(' ' + unit) if unit else ''}"


def format_output_value(call):
    """将函数输出格式化为可读字符串。"""
    output = call["output"]
    func   = call["function"]

    if isinstance(output, dict):
        parts = []
        for k, v in output.items():
            if isinstance(v, (int, float)):
                if "area" in k and "module" in k:
                    parts.append(f"面积 {v:.4f} m²")
                elif "area" in k:
                    parts.append(fmt_number(v / 1e6, "km²"))
                elif "efficiency" in k:
                    parts.append(f"效率 {v*100:.1f}%")
                elif "power" in k or "rated" in k:
                    parts.append(f"功率 {v} W")
                elif "irradiance" in k:
                    parts.append(f"辐照 {v} kWh/m²")
                elif "angle" in k or "tilt" in k:
                    parts.append(f"最优倾角 {v}°")
                else:
                    parts.append(str(v))
            else:
                parts.append(str(v))
        return " · ".join(parts)

    elif isinstance(output, tuple):
        return " / ".join(str(v) for v in output)


    elif isinstance(output, (int, float)):

        if "carbon_reduction" in func or "carbon" in func:
            return f"{output:,.2f} 万吨 CO₂"
        elif "tilt_angle" in func:  # ← 新增（须在 irradiance 之前）
            return f"{output:.2f}°"  # ← 新增
        elif "irradiance" in func and "generation" not in func:
            return f"{output} kWh/m²"
        elif "effective_hours" in func or "annual_effective" in func:
            return f"{output} h"
        elif "generation" in func or "electricity" in func:  # ② 提前，在 installed_capacity 之前
            return f"{output / 1e6:,.0f} GWh"
        elif "installed_capacity" in func:  # ① 提前，在 area 之前
            return fmt_number(output / 1e6, "GW")
            # ↓↓↓ 新增这两个分支，必须放在通用 area 判断之前 ↓↓↓
        elif "pv_module_area" in func or ("area" in func and "module" in func):
            return f"{output:.4f} m²"  # 单板面积，保留4位小数
        elif "installable_pv_panel_area" in func:
            return fmt_number(output / 1e6, "km²")
        # ↑↑↑ 新增结束 ↑↑↑
        elif "roof_area" in func or ("area" in func and "module" not in func):
            return fmt_number(output / 1e6, "km²")  # ③ area 放最后
        else:
            return fmt_number(output)
    return str(output)


def format_input_summary(call):
    """将函数输入格式化为简短描述。"""
    inp  = call["input"]
    if not isinstance(inp, dict):
        return str(inp)

    parts = []
    for k, v in inp.items():
        if v is None:
            continue
        if isinstance(v, dict):
            continue
        if isinstance(v, (int, float)):
            if "utilization_factor" in k:
                parts.append(f"利用系数={v}")
            elif "performance_ratio" in k:
                parts.append(f"PR={v}")
            elif "azimuth" in k:
                parts.append(f"方位角{v}°")
            elif "reflectance" in k:
                parts.append(f"反射率={v}")
            elif "step" in k:
                parts.append(f"步长={v}°")
            elif "year" in k:
                parts.append(f"{v}年")
        elif isinstance(v, str):
            parts.append(v)
    return " · ".join(parts) if parts else ""


def get_formula_text(func_name):
    """返回计算函数对应的公式。"""
    formulas = {
        "calculate_usable_roof_area_based_on_utilization_factor":
            "总面积 × 利用系数 = 可用面积",
        "calculate_annual_electricity_generation_from_usable_area":
            "年发电量 = 可用屋顶面积 × 太阳辐射 × 转换效率 × 性能比",
        "calculate_annual_electricity_generation_from_installable_area":
            "年发电量 = 可安装光伏板面积 × 太阳辐射 × 转换效率 × 性能比",
        "calculate_annual_electricity_generation_based_on_installed_capacity":
            "年发电量 = 装机容量 × 年有效利用小时数",
        "calculate_installed_capacity_from_usable_area":
            "装机容量 = 可用屋顶面积 ÷ 光伏组件面积 × 光伏组件功率",
        "calculate_installed_capacity_from_installable_area":
            "装机容量 = 可安装光伏板面积 ÷ 光伏组件面积 × 光伏组件功率",
        "calculate_carbon_reduction_based_on_annual_electricity_generation":
            "减碳量 = 年发电量 × 碳减排因子",
        "calculate_pv_module_area_from_dimensions":
            "长度 × 宽度 = 组件面积",
        "calculate_installable_pv_panel_area":
            "向下取整(可用屋顶面积 ÷ 排间距单元面积) × 单板面积",
        "calculate_optimal_tilt_angle_based_on_empirical_formula":  # ← 新增
            "β_opt = −0.0049×φ²+1.0888×φ",  # ← 新增
    }
    return formulas.get(func_name, "")


def format_branch_node(call):
    """返回 (主值字符串, 次要详情字符串) 元组。"""
    output = call["output"]
    func   = call["function"]

    if isinstance(output, dict):
        irradiance = output.get("annual_solar_irradiance_on_optimal_tilted_surface")
        tilt_angle = output.get("optimal_pv_array_tilt_angle")
        if irradiance is not None:
            if tilt_angle is not None:
                return f"{irradiance} kWh/m²  ·  {tilt_angle}°", ""
            return f"{irradiance} kWh/m²", ""

        eff   = output.get("pv_module_conversion_efficiency")
        power = output.get("pv_module_rated_power")
        if eff is not None and power is not None:
            return f"效率 {eff*100:.1f}% · {power} W", ""

    elif isinstance(output, tuple):
        return f"OM排放因子 {output[0]} / BM排放因子 {output[1]}", ""

    return format_output_value(call), ""


def infer_result_meta(call):
    """
    根据最终步骤函数名推断：标签、单位、主题色（sc）、背景色（sbg）、边框色（sbd）。
    """
    func = call["function"]
    if "carbon_reduction" in func or "carbon" in func:
        # ── 修复⑥：单位改为万吨 CO₂ ──
        return "年减碳量", "万吨 CO₂", "#059669", "#F0FDF4", "#6EE7B7"
    if "tilt_angle" in func:  # ← 新增（须在通用 solar 之前）
        return "最佳倾角", "°", "#D97706", "#FFFBEB", "#FCD34D"  # ← 新增
    if "electricity_generation" in func or "generation" in func:
        return "年发电量", "GWh", "#2563EB", "#EFF6FF", "#93C5FD"
    if "installed_capacity" in func or "capacity" in func:
        return "装机容量", "GW", "#7C3AED", "#F5F3FF", "#C4B5FD"
    if "roof_area" in func or "usable_area" in func:
        return "可用屋顶面积", "km²", "#D97706", "#FFFBEB", "#FCD34D"
    if "irradiance" in func or "solar" in func:
        return "年辐照量", "kWh/m²", "#0891B2", "#ECFEFF", "#67E8F9"
    label = FUNC_DISPLAY.get(func, func)
    return label, "", "#64748B", "#F1F5F9", "#94A3B8"


def detect_outliers(values):
    """
    简单异常值检测：若某值超过中位数 50 倍，则标记为异常。
    返回 bool 列表，True 表示该值为异常。
    """
    if len(values) < 2:
        return [False] * len(values)
    sorted_v = sorted(values)
    median   = sorted_v[len(sorted_v) // 2]
    if median == 0:
        return [False] * len(values)
    return [abs(v / median) > 50 for v in values]


# ============================================================
# 4. 构建流程图数据结构
# ============================================================

COLORS      = ["#E8913A", "#2563EB", "#7C3AED", "#DB2777", "#059669",
               "#0891B2", "#DC2626", "#4F46E5", "#CA8A04", "#7C2D12"]
COLOR_BG    = ["#FFF7ED", "#EFF6FF", "#F5F3FF", "#FDF2F8", "#ECFDF5",
               "#ECFEFF", "#FEF2F2", "#EEF2FF", "#FEFCE8", "#FFF7ED"]
COLOR_BORDER= ["#FDBA74", "#93C5FD", "#C4B5FD", "#F9A8D4", "#6EE7B7",
               "#67E8F9", "#FCA5A5", "#A5B4FC", "#FDE047", "#FDBA74"]


def build_flowchart(parsed):
    paths = split_into_paths(parsed["calls"])
    return {
        "query":  parsed["query"],
        "n_paths": len(paths),
        "paths":   paths,
    }


# ============================================================
# 5. 布局参数
# ============================================================

def _layout_params(n):
    TARGET_TOTAL = 2100
    if n <= 3:
        GAP = 56
    elif n == 4:
        GAP = 44
    else:
        GAP = 30
    CARD_W = max(260, TARGET_TOTAL // n - GAP)
    col_w  = CARD_W + GAP
    half_gap = GAP // 2
    return CARD_W, half_gap, col_w


# ============================================================
# 6. 生成 HTML
# ============================================================

def _arrow(color, size=28):
    h   = size + 6
    m   = size // 2
    tip = h - 2
    return (
        f'<svg width="{size}" height="{h}">'
        f'<path d="M{m} 0 L{m} {tip-6} M{m-5} {tip-12} L{m} {tip} L{m+5} {tip-12}" '
        f'stroke="{color}" stroke-width="2" fill="none" stroke-linecap="round"/></svg>'
    )


def _render_call(call, color, bg, border, is_last=False):
    parts     = []
    func      = call["function"]
    label     = FUNC_DISPLAY.get(func, func)
    formula   = get_formula_text(func)

    val_str, extra_detail = format_branch_node(call)
    input_detail          = format_input_summary(call)

    border_w     = "3px" if is_last else "2px"
    border_color = color if is_last else border
    border_style = (
        f"background:{bg}; border:{border_w} solid {border_color}; border-radius:12px;"
    )

    parts.append(
        f'<div style="width:100%; {border_style} padding:16px 18px; '
        f'text-align:center; box-sizing:border-box;">'
    )
    parts.append(
        f'  <div style="font-size:18px; font-weight:600; color:{color}; '
        f'opacity:.6; margin-bottom:5px;">{label}</div>'
    )
    parts.append(
        f'  <div style="font-size:{"25px" if is_last else "20px"}; '
        f'font-weight:{"800" if is_last else "700"}; color:{color}; '
        f'line-height:1.35; word-break:break-all;">{val_str}</div>'
    )
    if extra_detail:
        parts.append(
            f'  <div style="font-size:16px; color:{color}; opacity:.5; '
            f'margin-top:5px;">{extra_detail}</div>'
        )
    elif input_detail and len(input_detail) <= 60:
        parts.append(
            f'  <div style="font-size:16px; color:{color}; opacity:.5; '
            f'margin-top:4px;">{input_detail}</div>'
        )
    if formula:
        parts.append(
            f'  <div style="display:inline-block; font-size:15px; '
            f'background:rgba(0,0,0,.05); border-radius:4px; padding:3px 10px; '
            f'margin-top:5px; color:{color}; opacity:.7;">{formula}</div>'
        )
    parts.append('</div>')
    return parts


def generate_html(flowchart, output_path=None):
    """生成流程图 HTML，各路径并排展示。"""
    fc     = flowchart
    query  = fc["query"]
    paths  = fc["paths"]
    n      = fc["n_paths"]

    CARD_W, half_gap, col_w = _layout_params(n)

    # ── 汇总用：找每条路径最后一步的输出值（用于异常检测和汇总框）──
    result_calls  = [path[-1] for path in paths if path]
    result_values = []
    for rc in result_calls:
        v = rc["output"]
        result_values.append(v if isinstance(v, (int, float)) else None)

    numeric_vals = [v for v in result_values if v is not None]
    outlier_flags = detect_outliers(numeric_vals) if numeric_vals else []
    # 将异常标记对齐到 result_calls
    outlier_map = {}
    ni = 0
    for i, v in enumerate(result_values):
        if v is not None:
            outlier_map[i] = outlier_flags[ni] if ni < len(outlier_flags) else False
            ni += 1
        else:
            outlier_map[i] = False

    H = []
    H.append(f'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>计算流程图</title>
<style>
* {{ margin:0; padding:0; box-sizing:border-box; }}
body {{
  font-family: 'WenQuanYi Micro Hei','Microsoft YaHei','Noto Sans CJK SC',sans-serif;
  background:#F8FAFC; color:#1e293b;
  padding:50px 40px 80px;
  white-space:nowrap;
}}
.chart      {{ text-align:center; white-space:nowrap; }}
.paths-wrap {{ display:inline-block; white-space:nowrap; font-size:0; }}
.path-cell  {{
  display:inline-block;
  vertical-align:top;
  width:{CARD_W}px;
  margin:0 {half_gap}px;
  font-size:18px;
  text-align:center;
  white-space:normal;
}}
</style>
</head>
<body>
<div class="chart">
''')

    # ── 顶部：查询节点 ──
    H.append('<div>')
    H.append(
        f'<div style="background:#F1F5F9; border:2px solid #CBD5E1; border-radius:10px; '
        f'display:inline-block; padding:14px 44px; font-size:25px; font-weight:700;">'
        f'{query}</div>'
    )
    H.append('</div>')

    # ── 扇出箭头 ──
    total_w = n * col_w
    centers = [col_w // 2 + i * col_w for i in range(n)]
    mid     = total_w // 2

    H.append('<div>')
    H.append(f'<svg width="{total_w}" height="64" viewBox="0 0 {total_w} 64">')
    H.append(f'  <line x1="{mid}" y1="0" x2="{mid}" y2="18" stroke="#818CF8" stroke-width="2.5"/>')
    H.append(
        f'  <line x1="{centers[0]}" y1="18" x2="{centers[-1]}" y2="18" '
        f'stroke="#aaa" stroke-width="1.6" stroke-dasharray="6,5"/>'
    )
    for i, cx in enumerate(centers):
        c = COLORS[i % len(COLORS)]
        H.append(
            f'  <path d="M{cx} 18 L{cx} 52 M{cx-7} 43 L{cx} 54 L{cx+7} 43" '
            f'stroke="{c}" stroke-width="2.5" fill="none" stroke-linecap="round"/>'
        )
    H.append('</svg>')
    H.append('</div>')

    # ── 各路径并排 ──
    H.append('<div class="paths-wrap">')
    for i, path in enumerate(paths):
        c      = COLORS[i % len(COLORS)]
        bg     = COLOR_BG[i % len(COLOR_BG)]
        border = COLOR_BORDER[i % len(COLOR_BORDER)]

        # ── 路径标签：优先用日志中原始路径编号 ──
        path_num = path[0].get("path_num") if path else None
        label    = f"路径 {path_num}" if path_num is not None else f"路径 {i+1}"

        # 判断本路径是否异常
        is_outlier = outlier_map.get(i, False)
        header_bg  = "#FEF2F2" if is_outlier else bg
        header_bd  = "#DC2626" if is_outlier else c
        outlier_tip = (
            '<div style="font-size:15px; color:#DC2626; margin-top:3px;">⚠️ 数值异常，请核查单位</div>'
            if is_outlier else ""
        )

        H.append('<div class="path-cell">')
        H.append(
            f'<div style="background:{header_bg}; border:2.5px solid {header_bd}; '
            f'border-radius:10px; padding:10px 14px; text-align:center; '
            f'font-size:20px; font-weight:700; color:{header_bd};">'
            f'{label}{outlier_tip}</div>'
        )

        for j, call in enumerate(path):
            is_last = (j == len(path) - 1)
            H.append('<div style="display:flex; justify-content:center; padding:8px 0;">')
            H.append(_arrow(c))
            H.append('</div>')
            H.extend(_render_call(call, c, bg, border, is_last=is_last))

        H.append('</div>')  # path-cell

    H.append('</div>')  # paths-wrap

    # ── 汇聚箭头 ──
    H.append('<div>')
    H.append(f'<svg width="{total_w}" height="64" viewBox="0 0 {total_w} 64">')
    for i, cx in enumerate(centers):
        c = COLORS[i % len(COLORS)]
        H.append(f'  <path d="M{cx} 0 L{cx} 18" stroke="{c}" stroke-width="2.5" fill="none"/>')
    H.append(
        f'  <line x1="{centers[0]}" y1="18" x2="{centers[-1]}" y2="18" '
        f'stroke="#94A3B8" stroke-width="1.6" stroke-dasharray="6,5"/>'
    )
    rs_sc = "#059669"
    if result_calls:
        _, _, rs_sc, _, _ = infer_result_meta(result_calls[0])
    H.append(
        f'  <path d="M{mid} 18 L{mid} 48 M{mid-7} 40 L{mid} 50 L{mid+7} 40" '
        f'stroke="{rs_sc}" stroke-width="3" fill="none" stroke-linecap="round"/>'
    )
    H.append('</svg>')
    H.append('</div>')

    # ── 底部汇总框（排除异常值后统计）──
    valid_vals = [
        v for i, v in enumerate(result_values)
        if v is not None and not outlier_map.get(i, False)
    ]
    if valid_vals and result_calls:
        rs_label, rs_unit, rs_sc, rs_sbg, rs_sbd = infer_result_meta(result_calls[0])

        # ── 修复⑥：减碳量已是万吨 CO₂，直接用原值，不再换算 ──
        if "carbon" in result_calls[0]["function"]:
            display_vals = valid_vals
            unit_yr      = "万吨 CO₂/年"
            all_vals_str = "  ·  ".join(
                f"路径{result_calls[i].get('path_num','')}: {v:,.2f}"
                for i, v in enumerate(result_values)
                if v is not None
            )
            # 修改后
        elif "generation" in result_calls[0]["function"] or "electricity" in result_calls[0]["function"]:
            display_vals = [v / 1e6 for v in valid_vals]
            unit_yr = "GWh/年"
            all_vals_str = ""
        else:
            display_vals = [v / 1e9 for v in valid_vals]
            unit_yr = f"{rs_unit}/年"
            all_vals_str = ""

        avg = sum(display_vals) / len(display_vals)
        mn  = min(display_vals)
        mx  = max(display_vals)
        n_outlier = sum(1 for f in outlier_map.values() if f)
        outlier_note = (
            f'<div style="font-size:16px; color:#DC2626; margin-top:5px;">'
            f'⚠️ 已排除 {n_outlier} 条异常路径（数值偏差 &gt;50×中位数）</div>'
            if n_outlier > 0 else ""
        )

        H.append('<div style="margin-top:14px;">')
        H.append(
            f'<div style="background:{rs_sbg}; border:3px solid {rs_sbd}; '
            f'border-radius:14px; display:inline-block; padding:24px 60px; '
            f'text-align:center; min-width:520px;">'
        )
        H.append(
            f'  <div style="font-size:20px; font-weight:700; color:{rs_sc};">'
            f'{len(display_vals)} 条有效路径汇总（{rs_label}）</div>'
        )
        H.append(
            f'  <div style="font-size:35px; font-weight:800; color:{rs_sc}; '
            f'margin:8px 0 5px;">均值：{avg:,.2f} {unit_yr}</div>'
        )
        H.append(
            f'  <div style="font-size:20px; color:{rs_sc}; opacity:.75;">'
            f'范围：{mn:,.2f} ~ {mx:,.2f} {rs_unit}</div>'
        )
        if all_vals_str:
            H.append(
                f'  <div style="font-size:16px; color:#6B7280; margin-top:6px;">'
                f'{all_vals_str}</div>'
            )
        H.append(outlier_note)
        H.append('</div>')
        H.append('</div>')

    H.append('</div>')  # chart
    H.append('</body></html>')

    html = "\n".join(H)
    if output_path:
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(html)
    return html


# ============================================================
# 7. 生成 PNG
# ============================================================

def _find_wkhtmltoimage():
    import shutil
    path = shutil.which("wkhtmltoimage")
    if path:
        return path
    for p in [
        r"C:\Program Files\wkhtmltopdf\bin\wkhtmltoimage.exe",
        r"C:\Program Files (x86)\wkhtmltopdf\bin\wkhtmltoimage.exe",
    ]:
        if os.path.isfile(p):
            return p
    return None


def _generate_png_playwright(html_content, output_path):
    from playwright.sync_api import sync_playwright
    tmp = tempfile.NamedTemporaryFile(suffix=".html", delete=False, mode="w", encoding="utf-8")
    tmp.write(html_content)
    tmp.close()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page    = browser.new_page(
                viewport={"width": 8000, "height": 1200},
                device_scale_factor=3.0
            )
            page.goto(f"file:///{tmp.name.replace(os.sep, '/')}")
            page.wait_for_timeout(600)
            width  = page.evaluate("document.body.scrollWidth")
            height = page.evaluate("document.body.scrollHeight")
            page.set_viewport_size({"width": width + 20, "height": height + 40})
            page.screenshot(path=output_path, full_page=True)
            browser.close()
    finally:
        os.unlink(tmp.name)


def _generate_png_wkhtmltoimage(html_content, output_path, exe):
    import subprocess
    tmp = tempfile.NamedTemporaryFile(suffix=".html", delete=False, mode="w", encoding="utf-8")
    tmp.write(html_content)
    tmp.close()
    try:
        cmd    = [exe, "--width", "4000", "--quality", "95", tmp.name, output_path]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode not in (0, 1):
            raise RuntimeError(f"wkhtmltoimage failed: {result.stderr}")
    finally:
        os.unlink(tmp.name)


def generate_png(flowchart, output_path):
    """生成 PNG，优先用 Playwright，其次用 wkhtmltoimage，均失败则保存 HTML。"""
    html_content = generate_html(flowchart, output_path=None)

    try:
        _generate_png_playwright(html_content, output_path)
        return output_path
    except Exception as e_pw:
        print(f"[Playwright] 不可用: {e_pw}，尝试 wkhtmltoimage ...")

    exe = _find_wkhtmltoimage()
    if exe:
        try:
            _generate_png_wkhtmltoimage(html_content, output_path, exe)
            return output_path
        except Exception as e_wk:
            print(f"[wkhtmltoimage] 失败: {e_wk}")

    html_path = output_path.rsplit(".", 1)[0] + ".html"
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html_content)
    raise RuntimeError(
        f"无法生成 PNG。\n"
        f"已将 HTML 保存至: {html_path}\n"
        f"请安装 Playwright（pip install playwright && playwright install chromium）"
        f" 或 wkhtmltoimage（https://wkhtmltopdf.org/downloads.html）后重试。"
    )


# ============================================================
# 8. 对外接口（供 utils 自动调用）& 独立调试入口
# ============================================================

def convert(input_path: str, output_path: str) -> str:
    """
    将日志文件转换为流程图 PNG。

    Parameters
    ----------
    input_path  : 日志 txt 文件路径
    output_path : 输出 PNG 文件路径

    Returns
    -------
    output_path : 生成成功时返回输出路径字符串

    Raises
    ------
    FileNotFoundError : 找不到输入文件
    ValueError        : 日志中未解析到任何函数调用
    RuntimeError      : PNG 渲染失败（含回退 HTML 路径信息）
    """
    if not os.path.isfile(input_path):
        raise FileNotFoundError(f"[txt_to_flowchart] 找不到文件: {input_path}")

    print(f"[1/3] 解析日志: {input_path}")
    parsed = parse_log(input_path)

    if not parsed["calls"]:
        raise ValueError(
            "[txt_to_flowchart] 未能从日志中解析到任何函数调用，请检查日志格式。"
        )

    paths = split_into_paths(parsed["calls"])
    print(f"[2/3] 识别到 {len(paths)} 条路径，查询目标: {parsed['confirm_node'] or '(未识别)'}")
    print(f"      查询内容: {parsed['query'] or '(未识别)'}")

    flowchart = build_flowchart(parsed)

    print(f"[3/3] 生成图片: {output_path}")
    generate_png(flowchart, output_path)   # 失败时由 generate_png 内部抛 RuntimeError
    print(f"✅ 完成！输出文件: {output_path}")
    return output_path


# ── 独立运行入口（仅用于调试，生产环境请调用 convert()）──
def _main():
    # ============================================================
    # ★ 调试时在这里修改输入/输出路径
    # ============================================================
    input_path  = r"clean_log_20260322224339.txt"   # ← 改成你的日志文件路径
    output_path = r"chart_log_20260322224339.png"   # ← 改成你想要的输出路径
    # ============================================================

    try:
        convert(input_path, output_path)
    except (FileNotFoundError, ValueError) as e:
        print(f"[错误] {e}")
        sys.exit(1)
    except RuntimeError as e:
        print(f"[警告] {e}")


if __name__ == "__main__":
    _main()
