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


# 经济性评价算子及其可筛选输出字段（模块级常量，供多个函数共用）
ECONOMIC_OPERATOR = "calc_economic_feasibility_based_on_lcoe"
ECONOMIC_RESULT_FIELDS = {
    "levelized_cost_of_energy",
    "is_economically_feasible",
    "net_present_value",
    "net_present_value_payback_year",
    "internal_rate_of_return",
    "static_payback_year",
}

# 仅用于内部计算、不在流程图节点及底部汇总中展示的输出字段。
HIDDEN_OUTPUT_FIELDS = {"number_of_panels"}


def is_hidden_output_field(key):
    """统一判断是否属于不向用户展示的内部输出字段。"""
    normalized = str(key).strip().lower().replace(" ", "_")
    return normalized in HIDDEN_OUTPUT_FIELDS


# 只有包含组件排布/行间距计算的路径才展示组件长宽。
# 简化组只使用组件效率和额定功率，不展示未参与该路径计算的尺寸参数。
FINE_PATH_FUNCTIONS = {
    "calculate_roof_area_suitable_for_pv_layout",
    "calculate_single_pv_module_area_from_dimensions",
    "calculate_pv_module_area_from_dimensions",
    "calculate_minimum_pv_module_interrow_distance",
    "calculate_installable_pv_panel_area",
    "calculate_installed_capacity_from_installable_area",
}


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
    解析 Step4 生成的清洁日志，并兼容旧版详细日志。

    清洁日志格式：
        【用户查询】: ...
        【计算目标】: ...
        📂 [路径 N]
          步骤 M: function_name
            📥 输入: {...}       # 跳过步骤可能没有输入行
            📌 元数据: {...}     # 可选；各算子按需提供
            📤 输出: ...

    旧日志格式：
        查询: ...
        确认节点: ...
        --- 路径 N ---
        [成功]/[跳过]/[失败] 函数: ...
    """
    with open(filepath, "r", encoding="utf-8") as f:
        log_text = f.read()

    def find_header(patterns):
        for pattern in patterns:
            match = re.search(pattern, log_text, flags=re.MULTILINE)
            if match:
                return match.group(1).strip()
        return ""

    query = find_header([
        r"^\s*【用户查询】\s*[：:]\s*(.*)$",
        r"^\s*查询\s*[：:]\s*(.*)$",
    ])
    confirm_node = find_header([
        r"^\s*【计算目标】\s*[：:]\s*(\S+)",
        r"^\s*确认节点\s*[：:]\s*(\S+)",
    ])

    calls = []

    # ------------------------------------------------------------
    # A. 新版清洁日志
    # ------------------------------------------------------------
    new_path_pattern = re.compile(
        r"^\s*📂\s*\[路径\s*(\d+)\].*$",
        flags=re.MULTILINE
    )
    new_path_matches = list(new_path_pattern.finditer(log_text))

    if new_path_matches:
        for path_pos, path_match in enumerate(new_path_matches):
            path_index = int(path_match.group(1))
            section_start = path_match.end()
            section_end = (
                new_path_matches[path_pos + 1].start()
                if path_pos + 1 < len(new_path_matches)
                else len(log_text)
            )
            path_section = log_text[section_start:section_end]

            step_pattern = re.compile(
                r"^\s*步骤\s*(\d+)\s*:\s*([A-Za-z_]\w*)(.*)$",
                flags=re.MULTILINE
            )
            step_matches = list(step_pattern.finditer(path_section))

            for step_pos, step_match in enumerate(step_matches):
                step_start = step_match.end()
                step_end = (
                    step_matches[step_pos + 1].start()
                    if step_pos + 1 < len(step_matches)
                    else len(path_section)
                )
                step_section = path_section[step_start:step_end]

                func_name = step_match.group(2).strip()
                step_suffix = step_match.group(3).strip()
                status = "跳过" if "跳过" in step_suffix else "成功"

                input_match = re.search(
                    r"^\s*📥\s*输入\s*[：:]\s*(.*)$",
                    step_section,
                    flags=re.MULTILINE
                )
                output_match = re.search(
                    r"^\s*📤\s*输出\s*[：:]\s*(.*)$",
                    step_section,
                    flags=re.MULTILINE
                )
                metadata_match = re.search(
                    r"^\s*📌\s*元数据\s*[：:]\s*(.*)$",
                    step_section,
                    flags=re.MULTILINE
                )
                error_match = re.search(
                    r"^\s*(?:❌\s*)?错误\s*[：:]\s*(.*)$",
                    step_section,
                    flags=re.MULTILINE
                )

                input_raw = input_match.group(1).strip() if input_match else ""
                output_raw = output_match.group(1).strip() if output_match else ""
                metadata_raw = metadata_match.group(1).strip() if metadata_match else ""
                error_raw = error_match.group(1).strip() if error_match else ""

                calls.append({
                    "status": status,
                    "function": func_name,
                    "input": safe_eval(input_raw) if input_raw else {},
                    "output": (
                        safe_eval(output_raw) if output_raw
                        else error_raw
                    ),
                    # 通用元数据字段：不限定具体算子，也不改变原始内容。
                    "metadata": safe_eval(metadata_raw) if metadata_raw else {},
                    "input_raw": input_raw,
                    "output_raw": output_raw or error_raw,
                    "path_index": path_index,
                    "path_num": path_index,
                })

    # ------------------------------------------------------------
    # B. 旧版详细日志（包含成功、跳过、失败）
    # ------------------------------------------------------------
    else:
        old_path_pattern = re.compile(
            r"^\s*---\s*路径\s*(\d+)\b.*$",
            flags=re.MULTILINE
        )
        old_path_matches = list(old_path_pattern.finditer(log_text))

        if old_path_matches:
            sections = []
            for i, path_match in enumerate(old_path_matches):
                section_end = (
                    old_path_matches[i + 1].start()
                    if i + 1 < len(old_path_matches)
                    else len(log_text)
                )
                sections.append((int(path_match.group(1)),
                                 log_text[path_match.end():section_end]))
        else:
            sections = [(None, log_text)]

        call_header_pattern = re.compile(
            r"^\s*\[(成功|跳过|失败)\]\s*函数:\s*([^\s]+).*$",
            flags=re.MULTILINE
        )

        for path_index, section in sections:
            call_matches = list(call_header_pattern.finditer(section))

            for call_pos, call_match in enumerate(call_matches):
                body_start = call_match.end()
                body_end = (
                    call_matches[call_pos + 1].start()
                    if call_pos + 1 < len(call_matches)
                    else len(section)
                )
                body = section[body_start:body_end]

                input_match = re.search(
                    r"^\s*输入\s*[：:]\s*(.*)$",
                    body,
                    flags=re.MULTILINE
                )
                output_match = re.search(
                    r"^\s*输出\s*[：:]\s*(.*)$",
                    body,
                    flags=re.MULTILINE
                )
                metadata_match = re.search(
                    r"^\s*元数据\s*[：:]\s*(.*)$",
                    body,
                    flags=re.MULTILINE
                )
                error_match = re.search(
                    r"^\s*错误\s*[：:]\s*(.*)$",
                    body,
                    flags=re.MULTILINE
                )

                input_raw = input_match.group(1).strip() if input_match else ""
                output_raw = output_match.group(1).strip() if output_match else ""
                metadata_raw = metadata_match.group(1).strip() if metadata_match else ""
                error_raw = error_match.group(1).strip() if error_match else ""

                calls.append({
                    "status": call_match.group(1).strip(),
                    "function": call_match.group(2).strip(),
                    "input": safe_eval(input_raw) if input_raw else {},
                    "output": (
                        safe_eval(output_raw) if output_raw
                        else error_raw
                    ),
                    "metadata": safe_eval(metadata_raw) if metadata_raw else {},
                    "input_raw": input_raw,
                    "output_raw": output_raw or error_raw,
                    "path_index": path_index,
                    "path_num": path_index,
                })

    return {
        "query": query,
        "confirm_node": confirm_node,
        "calls": calls,
    }


def get_operator_metadata(call):
    """读取算子的通用执行元数据；不对元数据内容作算子类型假设。"""
    metadata = call.get("metadata")
    return metadata if isinstance(metadata, dict) else {}


def get_pv_module_selection(call):
    """读取组件查询算子提供的实际组件选型信息。"""
    metadata = get_operator_metadata(call)
    selection = metadata.get("pv_module_selection", {})
    return selection if isinstance(selection, dict) else {}


# ============================================================
# 2. 拆分路径
# ============================================================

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
        "查询碳排放因子",
    "query_pv_module_parameters":
        "查询光伏组件参数",
    "query_optimal_tilt_angle_and_annual_solar_irradiance_on_optimal_tilted_surface_from_gsa":
        "从GSA中查询最佳倾角和倾斜面辐照",
    "query_annual_solar_irradiance_on_horizontal_surface_from_gsa":
        "从GSA中查询水平辐照",
    "query_annual_solar_irradiance_on_horizontal_surface_from_cams":
        "从CAMS中查询水平辐照",
    "query_annual_solar_irradiance_on_horizontal_surface_from_cmas":
        "从CAMS中查询水平辐照",
    "query_annual_solar_irradiance_on_horizontal_surface_from_cswd":
        "从CSWD中查询水平辐照",
    "query_total_building_roof_area":
        "查询屋顶总面积",
    "query_latitude":
        "查询纬度",
    # 辐照模型类
    "calculate_optimal_tilt_angle_and_annual_solar_irradiance_using_cmas_hay_model":
        "基于Hay辐射模型和CAMS数据集计算最佳倾角和倾斜面辐照",
    "calculate_optimal_tilt_angle_and_annual_solar_irradiance_using_cams_hay_model":
        "基于Hay辐射模型和CAMS数据集计算最佳倾角和倾斜面辐照",
    "calculate_optimal_tilt_angle_and_annual_solar_irradiance_using_cswd_hay_model":
        "基于Hay辐射模型和CSWD数据集计算最佳倾角和倾斜面辐照",
    # 光伏板面积类
    "calculate_estimated_installable_pv_panel_area_based_on_utilization_factor":
        "基于经验系数粗略估计可安装光伏板面积",
    "calculate_roof_area_suitable_for_pv_layout":
        "计算可用于铺设光伏板的屋顶面积",
    "calculate_minimum_pv_module_interrow_distance":
        "计算最小安装间距",
    "calculate_pv_module_area_from_dimensions":   # ← 新增
        "计算单个光伏板面积",
    "calculate_single_pv_module_area_from_dimensions":
        "计算单个光伏板面积",
    "calculate_installable_pv_panel_area":        # ← 新增
        "计算可安装光伏板的面积",
    # 装机和发电量类
    "calculate_installed_capacity_from_installable_area":
        "基于可安装光伏板的面积计算装机容量",
    "calculate_annual_electricity_generation_based_on_installed_capacity_and_dynamic_power":
        "基于装机容量和动态功率计算年发电量",
    "calculate_annual_electricity_generation_based_on_installed_capacity_and_rated_power":
        "基于装机容量和额定功率计算年发电量",
    "calculate_installed_capacity_and_annual_electricity_generation_based_on_estimated_installable_pv_panel_area":
        "基于粗略估计的可安装光伏板面积计算装机容量和年发电量",
    # 经济性
    "calc_economic_feasibility_based_on_lcoe":
        "评估经济可行性和经济效益",
    # 减碳量
    "calculate_carbon_reduction_based_on_annual_electricity_generation":
        "计算减碳量",
}

def _format_economic_value(key, value):
    """格式化经济算子的单个指标，所有数值统一保留两位小数。"""
    if key == "net_present_value":
        return (
            f"净现值 {value / 1e8:,.2f} 亿元"
            if value is not None else "净现值无有效结果"
        )
    if key == "levelized_cost_of_energy":
        return (
            f"平准化度电成本 {value:.2f} 元/kWh"
            if value is not None else "平准化度电成本无有效结果"
        )
    if key == "internal_rate_of_return":
        return (
            f"内部收益率 {value * 100:.2f}%"
            if value is not None else "内部收益率无有效解"
        )
    if key == "static_payback_year":
        return (
            f"静态投资回收期 {value:.2f} 年"
            if value is not None else "静态投资回收期未回收"
        )
    if key == "net_present_value_payback_year":
        return (
            f"动态投资回收期 {value:.2f} 年"
            if value is not None else "动态投资回收期未回收"
        )
    if key == "is_economically_feasible":
        return f"经济可行性：{'可行' if value else '不可行'}"
    return f"{key}：{value}"


def _format_dict_item(key, value):
    """格式化字典输出中的单个已知数值字段。"""
    if is_hidden_output_field(key):
        return None
    if isinstance(value, bool):
        if "feasible" in key or "feasibility" in key:
            return f"经济可行性：{'可行' if value else '不可行'}"
        return f"{key.replace('_', ' ')}：{'是' if value else '否'}"

    if value is None:
        return f"{key.replace('_', ' ')}：无有效结果"

    if not isinstance(value, (int, float)):
        return None

    if key == "installed_capacity":
        return f"装机容量 {value / 1e6:,.2f} GW"
    if key == "annual_electricity_generation":
        return f"年发电量 {value / 1e6:,.2f} GWh"
    if key == "net_present_value":
        return f"净现值 {value / 1e8:,.2f} 亿元"
    if key == "levelized_cost_of_energy":
        return f"平准化度电成本 {value:.2f} 元/kWh"
    if key == "internal_rate_of_return":
        return f"内部收益率 {value * 100:.2f}%"
    if key in ("static_payback_year", "net_present_value_payback_year"):
        label = "静态投资回收期" if key == "static_payback_year" else "动态投资回收期"
        return f"{label} {value:.2f} 年"
    if key == "pv_module_conversion_efficiency":
        return f"转换效率 {value * 100:.2f}%"
    if key == "pv_module_rated_power":
        return f"额定功率 {value:.2f} W"
    if key in ("pv_module_width", "pv_module_length"):
        label = "组件宽度" if key == "pv_module_width" else "组件长度"
        return f"{label} {value:.2f} m"
    if key in (
        "roof_area_suitable_for_pv_layout",
        "estimated_installable_pv_panel_area",
        "installable_pv_panel_area",
    ) or "roof_area" in key:
        return f"{value / 1e6:,.2f} km²"
    if "area" in key and "module" in key:
        return f"组件面积 {value:.2f} m²"
    if "irradiance" in key:
        return f"{value:,.2f} kWh/m²"
    if "tilt" in key or "angle" in key:
        return f"{value:.2f}°"
    return f"{key.replace('_', ' ')}：{value:,.2f}"


def format_output_value(call):
    """将算子输出格式化为流程图可读文本；不改变任何原始计算值。"""
    output = get_display_output(call)
    func = call.get("function", "")

    # bool 必须在数值判断之前，避免 True/False 被当成 1/0。
    if isinstance(output, bool):
        if "feasible" in func or "feasibility" in func:
            return "可行" if output else "不可行"
        return "是" if output else "否"

    if isinstance(output, dict):
        # 组件参数查询：实际选型来自算子元数据，不从用户输入推断。
        if func == "query_pv_module_parameters":
            selection = get_pv_module_selection(call)
            brand = selection.get("brand")
            model = selection.get("model")
            module_name = " ".join(str(v) for v in (brand, model) if v)

            if module_name:
                return f"{module_name}"

            # 兼容旧版日志：旧版仅记录 pv_cell_type。
            legacy_type = (call.get("input") or {}).get("pv_cell_type")
            return f"组件类型：{legacy_type}" if legacy_type else "实际选用组件：未记录"

        # 经济性算子：通常已按意图筛选为一个字段；未识别意图时兼容完整输出。
        if func == ECONOMIC_OPERATOR:
            parts = [_format_economic_value(k, v) for k, v in output.items()]
            return " · ".join(parts)

        # 关联输出：装机容量和年发电量同时显示。
        if "installed_capacity" in output and "annual_electricity_generation" in output:
            return (
                f"装机容量 {output['installed_capacity'] / 1e6:,.2f} GW"
                f" · 年发电量 {output['annual_electricity_generation'] / 1e6:,.2f} GWh"
            )

        # 最佳倾角与倾斜面辐照量同时显示，忽略逐时数组等内部数据。
        irradiance = output.get("annual_solar_irradiance_on_optimal_tilted_surface")
        tilt_angle = output.get("optimal_pv_array_tilt_angle")
        if irradiance is not None or tilt_angle is not None:
            parts = []
            if irradiance is not None:
                parts.append(f"年倾斜面辐照量 {irradiance:,.2f} kWh/m²")
            if tilt_angle is not None:
                parts.append(f"最佳倾角 {tilt_angle:.2f}°")
            return " · ".join(parts)

        parts = []
        for key, value in output.items():
            formatted = _format_dict_item(key, value)
            if formatted is not None:
                parts.append(formatted)
        return " · ".join(parts)

    if isinstance(output, tuple):
        return " / ".join(f"{v:.2f}" if isinstance(v, (int, float)) else str(v) for v in output)

    if isinstance(output, (int, float)):
        if "carbon_reduction" in func or "carbon" in func:
            return f"{output:,.2f} 万吨 CO₂"
        if "tilt_angle" in func or "optimal_tilt" in func:
            return f"{output:.2f}°"
        if "irradiance" in func and "generation" not in func:
            return f"{output:,.2f} kWh/m²"
        if "effective_hours" in func or "annual_effective" in func:
            return f"{output:,.2f} h"
        if "generation" in func or "electricity" in func:
            return f"{output / 1e6:,.2f} GWh"
        if "installed_capacity" in func or "capacity" in func:
            return f"{output / 1e6:,.2f} GW"
        if "pv_module_area" in func or ("area" in func and "module" in func):
            return f"{output:,.2f} m²"
        if "installable_pv_panel_area" in func or "roof_area" in func or "usable_area" in func:
            return f"{output / 1e6:,.2f} km²"
        if "latitude" in func:
            return f"{output:.2f}°"
        if "interrow_distance" in func:
            return f"{output:.2f} m"
        return f"{output:,.2f}"

    return str(output)



def format_input_summary(call):
    """将函数输入格式化为简短描述；组件查询显示用户提供的筛选条件。"""
    inp = call.get("input")
    func = call.get("function", "")

    if not isinstance(inp, dict):
        return str(inp) if inp is not None else ""

    if func == "query_pv_module_parameters":
        selection = get_pv_module_selection(call)

        requested_brand = selection.get("requested_brand")
        requested_model = selection.get("requested_model")

        # 兼容没有 metadata 的新版日志：从实际输入字段读取筛选条件。
        if requested_brand is None:
            requested_brand = inp.get("pv_cell_brand")
        if requested_model is None:
            requested_model = inp.get("pv_module_model")

        # 过滤内部默认标记，避免在流程图中暴露内部调度值。
        sentinel = "__AUTO_DEFAULT_PV_MODULE__"
        if requested_brand == sentinel:
            requested_brand = None
        if requested_model == sentinel:
            requested_model = None

        parts = []
        if requested_brand:
            parts.append(f"用户指定品牌：{requested_brand}")
        if requested_model:
            parts.append(f"用户指定型号：{requested_model}")

        if parts:
            return "；".join(parts)

        # 兼容旧版日志。
        legacy_type = inp.get("pv_cell_type")
        return f"组件类型：{legacy_type}" if legacy_type else "用户未指定品牌和型号"

    parts = []
    for key, value in inp.items():
        if key == "region":
            continue

        key_lower = str(key).lower()
        if any(token in key_lower for token in ("azimuth", "reflectance", "step")):
            continue

        if value is None or isinstance(value, dict):
            continue

        if isinstance(value, bool):
            parts.append(f"{key}={'是' if value else '否'}")
        elif isinstance(value, (int, float)):
            if "rooftop_suitability_factor_excluding_array_spacing" in key:
                parts.append(f"屋顶适宜性系数={value:.2f}")
            elif "utilization_factor" in key:
                parts.append(f"利用系数={value:.2f}")
            elif key == "pv_system_performance_ratio":
                parts.append(f"系统性能比（PR）={value:.2f}")
            elif key == "inverter_efficiency":
                parts.append(f"逆变器效率={value:.2f}")
            elif key == "other_system_performance_ratio":
                parts.append(f"其他系统损失保留系数={value:.2f}")
            elif "year" in key:
                parts.append(f"{int(value)}年")
        elif isinstance(value, str):
            # 仅展示有助于理解路径的数据源等必要文本输入。
            if key in ("data_source", "radiation_source", "pv_cell_type"):
                label = key.replace("_", " ")
                parts.append(f"{label}：{value}")

    return " · ".join(parts) if parts else ""



def get_formula_text(func_name):
    """返回计算函数对应的公式。"""

    formulas = {

        # =====================================================
        # 1. 屋顶面积与可安装光伏板面积
        # =====================================================

        # 简化路径：屋顶总面积 × 综合可利用系数（默认0.35）
        "calculate_estimated_installable_pv_panel_area_based_on_utilization_factor":
            "A_est = A_roof,total × f_utilization（默认0.35）",
        # 精细路径：排除非排布因素后的适宜屋顶面积
        "calculate_roof_area_suitable_for_pv_layout":
            "A_suitable = A_roof,total × f_suitable（默认0.5）",
        # 单块组件面积
        "calculate_single_pv_module_area_from_dimensions":
            "A_module = L_module × W_module",
        # 组件最小行间距
        "calculate_minimum_pv_module_interrow_distance":
            "D = L·cosθ + L·sinθ·S；S = (0.707·tanφ + 0.4338)/(0.707 − 0.4338·tanφ)",
        # 根据屋顶面积和组件排布计算可安装组件面积
        "calculate_installable_pv_panel_area":
            "N = floor(A_suitable / (W_module × D))；A_installable = N × A_module",
        # =====================================================
        # 2. 装机容量计算
        # =====================================================
        # 基于组件数量和额定功率计算装机容量
        "calculate_installed_capacity_from_installable_area":
            "P_installed = N_panels × P_module / 1000（kW）",

        # 简化路径：联合计算装机容量和年发电量
        "calculate_installed_capacity_and_annual_electricity_generation_based_on_estimated_installable_pv_panel_area":
            "P_installed = A_est × η_STC；E_year = A_est × H_horizontal × η_STC × PR（默认PR=0.8）",

        # =====================================================
        # 3. 最佳倾角与倾斜面辐射
        # =====================================================

        # CAMS + Hay模型（15分钟辐射区间积分）
        "calculate_optimal_tilt_angle_and_annual_solar_irradiance_using_cmas_hay_model":
            "Hay模型（15分钟区间积分）：Iβ = I_b·R_b + I_H·ρ·(1−cosβ)/2 + I_d·[f_Hw·R_b + (1+cosβ)(1−f_Hw)/2]；β_opt = argmaxβ ΣIβ",
        "calculate_optimal_tilt_angle_and_annual_solar_irradiance_using_cams_hay_model":
            "Hay模型（15分钟区间积分）：Iβ = I_b·R_b + I_H·ρ·(1−cosβ)/2 + I_d·[f_Hw·R_b + (1+cosβ)(1−f_Hw)/2]；β_opt = argmaxβ ΣIβ",

        # CSWD + Hay模型（逐小时计算）
        "calculate_optimal_tilt_angle_and_annual_solar_irradiance_using_cswd_hay_model":
            "Hay模型（逐小时）：Iβ = I_b·R_b + I_H·ρ·(1−cosβ)/2 + I_d·[f_Hw·R_b + (1+cosβ)(1−f_Hw)/2]；β_opt = argmaxβ ΣIβ",

        # 旧版Liu-Jordan模型，保留兼容
        "calculate_optimal_tilt_angle_and_annual_solar_irradiance_using_liujordan_model":
            "Iβ = I_b·R_b + I_H·ρ·(1−cosβ)/2 + I_d·(1+cosβ)/2；β_opt = argmaxβ ΣIβ",
        # =====================================================
        # 4. 基于装机容量计算年发电量
        # =====================================================
        # 固定PR模型：PR=0.8
        "calculate_annual_electricity_generation_based_on_installed_capacity_and_rated_power":
            "E_year = P_installed × (H_POA / G_STC) × PR（默认PR=0.8，G_STC=1 kW/m²）",
        # 动态功率模型：NOCT温度修正 + 其他系统损失 + 逆变器效率
        "calculate_annual_electricity_generation_based_on_installed_capacity_and_dynamic_power":
            "v_adj=max(0.001,0.51v)；T_cell=T_amb+(G_POA/800)(T_NOCT−20)(1−η_STC/(τα))·9.5/(5.7+3.8v_adj)；P_AC,t=P_installed·(G_POA,t/1000)·max[0,1+γ_pmp(T_cell,t−25)]·η_inv（默认0.96）·f_other（默认0.86）；E_year=Σ(P_AC,t×1h)",
        # =====================================================
        # 5. 经济性评价
        # =====================================================
        "calc_economic_feasibility_based_on_lcoe":
            "LCOE = 折现总成本 / 折现发电量；NPV = 电价 × 折现发电量 − 折现总成本；IRR满足NPV(r)=0",
        # =====================================================
        # 6. 碳减排
        # =====================================================
        "calculate_carbon_reduction_based_on_annual_electricity_generation":
            "减碳量 = 年发电量 × 碳减排因子",
    }
    return formulas.get(func_name, "")


def get_display_output(call):
    """
    根据用户确认的目标节点筛选算子输出。

    仅对经济性评价算子进行筛选；其他多输出算子保留完整输出。
    如果确认节点无法与经济算子的输出字段匹配，则保留完整结果，
    避免因节点名称不一致而误删信息。
    """
    output = call.get("output")
    func = call.get("function")

    if not isinstance(output, dict):
        return output

    if func != ECONOMIC_OPERATOR:
        return output

    confirmed_node = str(call.get("_confirmed_node", "")).strip()

    if confirmed_node in ECONOMIC_RESULT_FIELDS and confirmed_node in output:
        return {confirmed_node: output[confirmed_node]}

    return output


def format_branch_node(call):
    """返回 (主值字符串, 次要详情字符串) 元组。"""
    output = get_display_output(call)
    func = call.get("function", "")

    if isinstance(output, dict):
        # 光伏组件参数：所有路径展示实际选中的品牌/型号、效率和额定功率；
        # 只有实际采用组件排布的精细路径展示长、宽。

        if func == "query_pv_module_parameters":
            selection = get_pv_module_selection(call)
            brand = selection.get("brand")
            model = selection.get("model")
            module_name = " ".join(str(v) for v in (brand, model) if v)

            if module_name:
                secondary_detail = f"{module_name}"
            else:
                # 兼容旧版日志
                legacy_type = (call.get("input") or {}).get("pv_cell_type")
                secondary_detail = (
                    f"组件类型：{legacy_type}"
                    if legacy_type else "实际选用组件：未记录"
                )

            # 主体参数：放在节点中间
            main_parts = []

            efficiency = output.get("pv_module_conversion_efficiency")
            rated_power = output.get("pv_module_rated_power")

            if efficiency is not None:
                main_parts.append(f"转换效率 {efficiency * 100:.2f}%")

            if rated_power is not None:
                main_parts.append(f"额定功率 {rated_power:.2f} W")

            # 只有精细路径展示组件尺寸
            if call.get("_is_fine_path"):
                width = output.get("pv_module_width")
                length = output.get("pv_module_length")

                if width is not None and length is not None:
                    main_parts.append(
                        f"组件尺寸 {length:.2f} m × {width:.2f} m"
                    )

            main_value = " · ".join(main_parts) if main_parts else "组件参数未记录"

            # 主体参数在前，品牌型号在后
            return main_value, secondary_detail

        # 最佳倾角与年倾斜面辐照量成对展示。
        irradiance = output.get(
            "annual_solar_irradiance_on_optimal_tilted_surface"
        )
        tilt_angle = output.get("optimal_pv_array_tilt_angle")
        if irradiance is not None or tilt_angle is not None:
            parts = []
            if irradiance is not None:
                parts.append(f"年倾斜面辐照量 {irradiance:,.2f} kWh/m²")
            if tilt_angle is not None:
                parts.append(f"最佳倾角 {tilt_angle:.2f}°")
            return " · ".join(parts), ""

        # 简化路径联合算子：装机容量与年发电量成对展示。
        installed_capacity = output.get("installed_capacity")
        annual_generation = output.get("annual_electricity_generation")
        if installed_capacity is not None and annual_generation is not None:
            return (
                f"装机容量 {installed_capacity / 1e6:,.2f} GW"
                f" · 年发电量 {annual_generation / 1e6:,.2f} GWh",
                ""
            )

    elif isinstance(output, tuple):
        return " / ".join(str(v) for v in output), ""

    return format_output_value(call), ""



def infer_result_meta(call):
    """根据最终算子推断汇总标签、单位和主题色。"""
    func = call.get("function", "")

    if func == ECONOMIC_OPERATOR:
        node = str(call.get("_confirmed_node", "")).strip()
        economic_meta = {
            "net_present_value": ("净现值", "亿元"),
            "levelized_cost_of_energy": ("平准化度电成本", "元/kWh"),
            "internal_rate_of_return": ("内部收益率", "%"),
            "static_payback_year": ("静态投资回收期", "年"),
            "net_present_value_payback_year": ("动态投资回收期", "年"),
            "is_economically_feasible": ("经济可行性", ""),
        }
        label, unit = economic_meta.get(node, ("经济性评价结果", ""))
        return label, unit, "#D97706", "#FFFBEB", "#FCD34D"

    if "carbon_reduction" in func or "carbon" in func:
        return "年减碳量", "万吨 CO₂", "#059669", "#F0FDF4", "#6EE7B7"
    if "tilt_angle" in func:
        return "最佳倾角", "°", "#D97706", "#FFFBEB", "#FCD34D"
    if "electricity_generation" in func or "generation" in func:
        return "年发电量", "GWh", "#2563EB", "#EFF6FF", "#93C5FD"
    if "installed_capacity" in func or "capacity" in func:
        return "装机容量", "GW", "#7C3AED", "#F5F3FF", "#C4B5FD"
    if "roof_area_suitable_for_pv_layout" in func:
        return "适宜光伏排布屋顶面积", "km²", "#D97706", "#FFFBEB", "#FCD34D"
    if "estimated_installable_pv_panel_area" in func:
        return "估算可安装光伏板面积", "km²", "#D97706", "#FFFBEB", "#FCD34D"
    if "installable_pv_panel_area" in func:
        return "可安装光伏板面积", "km²", "#D97706", "#FFFBEB", "#FCD34D"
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


def build_flowchart(parsed, confirmed_node=None):
    """构建流程图数据结构，并标记查询目标和精细排布路径。"""
    confirmed_node = (
        confirmed_node
        or parsed.get("confirm_node", "")
        or ""
    )
    paths = split_into_paths(parsed["calls"])

    enriched_paths = []
    for path in paths:
        # 以实际出现的排布/组件尺寸算子识别精细组路径。
        is_fine_path = any(
            call.get("function") in FINE_PATH_FUNCTIONS
            for call in path
        )

        enriched_path = []
        for call in path:
            enriched_call = dict(call)
            enriched_call["_confirmed_node"] = confirmed_node
            enriched_call["_is_fine_path"] = is_fine_path
            enriched_path.append(enriched_call)
        enriched_paths.append(enriched_path)

    return {
        "query": parsed.get("query", ""),
        "confirmed_node": confirmed_node,
        "n_paths": len(enriched_paths),
        "paths": enriched_paths,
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
    """渲染单个算子节点；默认不展示公式，突出名称、结果和必要参数。"""
    parts = []
    func = call["function"]
    label = FUNC_DISPLAY.get(func, func)

    val_str, extra_detail = format_branch_node(call)
    input_detail = format_input_summary(call)

    border_w = "3px" if is_last else "2px"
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
        f'line-height:1.35; word-break:break-word;">{val_str}</div>'
    )

    # 有专门详情时展示详情；否则显示必要输入摘要。
    if extra_detail:
        parts.append(
            f'  <div style="font-size:16px; color:{color}; opacity:.72; '
            f'margin-top:5px; line-height:1.4;">{extra_detail}</div>'
        )
    elif input_detail and len(input_detail) <= 72:
        parts.append(
            f'  <div style="font-size:15px; color:{color}; opacity:.62; '
            f'margin-top:4px; line-height:1.35;">{input_detail}</div>'
        )

    # 公式仍保留在 get_formula_text() 中供将来需要时调用，当前流程图不默认展示。
    parts.append('</div>')
    return parts



def generate_html(flowchart, output_path=None):
    """生成流程图 HTML，各路径并排展示，支持字典、数值和布尔值输出。"""

    fc = flowchart
    query = fc["query"]
    paths = fc["paths"]
    n = fc["n_paths"]

    if not paths:
        html = (
            "<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"UTF-8\">"
            "<title>计算流程图</title></head><body>"
            "<div style=\"font-family:Microsoft YaHei,sans-serif;padding:40px;\">"
            "未解析到可展示的计算路径，请检查日志格式。</div></body></html>"
        )
        if output_path:
            with open(output_path, "w", encoding="utf-8") as f:
                f.write(html)
        return html

    CARD_W, half_gap, col_w = _layout_params(n)

    # =====================================================
    # 1. 提取每条路径的最终输出
    # =====================================================

    result_calls = []
    result_path_indices = []

    for i, path in enumerate(paths):
        if path:
            result_calls.append(path[-1])
            result_path_indices.append(i)

    # 按指标分别建立汇总组，避免不同指标混合统计
    metric_groups = OrderedDict()

    # 每条路径是否存在数值异常
    path_outlier_flags = {}

    # 统一的颜色配置
    COLOR_AREA = ("#D97706", "#FFFBEB", "#FCD34D")
    COLOR_CAPACITY = ("#7C3AED", "#F5F3FF", "#C4B5FD")
    COLOR_GENERATION = ("#2563EB", "#EFF6FF", "#93C5FD")
    COLOR_CARBON = ("#059669", "#F0FDF4", "#6EE7B7")
    COLOR_IRRADIANCE = ("#0891B2", "#ECFEFF", "#67E8F9")
    COLOR_ECONOMIC = ("#D97706", "#FFFBEB", "#FCD34D")
    COLOR_DEFAULT = ("#64748B", "#F1F5F9", "#94A3B8")

    def add_numeric_metric(
        label, unit, value, scale, colors, path_index
    ):
        """添加一个数值指标，排除布尔值。"""

        if isinstance(value, bool):
            return

        if not isinstance(value, (int, float)):
            return

        value = float(value)

        # 排除 NaN 和无穷大
        if value != value or abs(value) == float("inf"):
            return

        key = ("numeric", label, unit)

        if key not in metric_groups:
            metric_groups[key] = {
                "type": "numeric",
                "label": label,
                "unit": unit,
                "colors": colors,
                "items": []
            }

        metric_groups[key]["items"].append({
            "path_index": path_index,
            "raw_value": value,
            "display_value": value * scale
        })

    def add_bool_metric(label, value, path_index):
        """添加布尔指标，只统计True和False的数量。"""

        if not isinstance(value, bool):
            return

        key = ("bool", label)

        if key not in metric_groups:
            metric_groups[key] = {
                "type": "bool",
                "label": label,
                "unit": "",
                "colors": COLOR_CARBON,
                "items": []
            }

        metric_groups[key]["items"].append({
            "path_index": path_index,
            "value": value
        })

    # =====================================================
    # 2. 字典输出字段与单位映射
    # =====================================================

    dict_specs = {
        # 装机容量：kW → GW
        "installed_capacity":
            ("装机容量", "GW", 1e-6, COLOR_CAPACITY),

        # 年发电量：kWh → GWh
        "annual_electricity_generation":
            ("年发电量", "GWh", 1e-6, COLOR_GENERATION),

        # 屋顶及光伏板面积：m² → km²
        "roof_area_suitable_for_pv_layout":
            ("适宜光伏排布屋顶面积", "km²", 1e-6, COLOR_AREA),

        "estimated_installable_pv_panel_area":
            ("估算可安装光伏板面积", "km²", 1e-6, COLOR_AREA),

        "installable_pv_panel_area":
            ("可安装光伏板面积", "km²", 1e-6, COLOR_AREA),

        # 辐射与倾角
        "annual_solar_irradiance_on_optimal_tilted_surface":
            ("年倾斜面辐照量", "kWh/m²", 1.0, COLOR_IRRADIANCE),

        "annual_solar_irradiance_on_horizontal_surface":
            ("年水平面辐照量", "kWh/m²", 1.0, COLOR_IRRADIANCE),

        "optimal_pv_array_tilt_angle":
            ("最佳倾角", "°", 1.0, COLOR_AREA),

        # 经济指标
        "levelized_cost_of_energy":
            ("平准化度电成本", "元/kWh", 1.0, COLOR_ECONOMIC),

        "net_present_value":
            ("净现值", "亿元", 1e-8, COLOR_ECONOMIC),

        "internal_rate_of_return":
            ("内部收益率", "%", 100.0, COLOR_ECONOMIC),

        "net_present_value_payback_year":
            ("动态投资回收期", "年", 1.0, COLOR_ECONOMIC),

        "static_payback_year":
            ("静态投资回收期", "年", 1.0, COLOR_ECONOMIC),

        # 组件参数
        "pv_module_conversion_efficiency":
            ("组件转换效率", "%", 100.0, COLOR_DEFAULT),

        "pv_module_rated_power":
            ("组件额定功率", "W", 1.0, COLOR_DEFAULT),
    }

    # =====================================================
    # 3. 按输出类型提取最终指标
    # =====================================================

    for path_index, call in zip(result_path_indices, result_calls):

        output = get_display_output(call)
        func = call["function"]

        # -------------------------------------------------
        # A. 字典输出：逐字段识别
        # -------------------------------------------------
        if isinstance(output, dict):

            for key, value in output.items():
                if is_hidden_output_field(key):
                    continue

                # 布尔字段必须优先判断，不能当成数值
                if isinstance(value, bool):

                    if "feasible" in key or "feasibility" in key:
                        label = "经济可行性"
                    else:
                        label = key.replace("_", " ")

                    add_bool_metric(label, value, path_index)
                    continue

                # None不参与数值统计
                if value is None:
                    continue

                if not isinstance(value, (int, float)):
                    continue

                # 已知字段使用明确的单位和换算规则
                if key in dict_specs:
                    label, unit, scale, colors = dict_specs[key]

                else:
                    # 未预先配置的数值字段保留原始值
                    label = key.replace("_", " ")
                    unit = ""
                    scale = 1.0
                    colors = COLOR_DEFAULT

                add_numeric_metric(
                    label, unit, value, scale,
                    colors, path_index
                )

        # -------------------------------------------------
        # B. 布尔值单独处理
        # -------------------------------------------------
        elif isinstance(output, bool):

            if "feasible" in func or "feasibility" in func:
                label = "经济可行性"
            else:
                label = FUNC_DISPLAY.get(func, func)

            add_bool_metric(label, output, path_index)

        # -------------------------------------------------
        # C. 普通数值单值输出
        # -------------------------------------------------
        elif isinstance(output, (int, float)):

            label, unit, sc, sbg, sbd = infer_result_meta(call)

            # 根据算子实际输出单位进行转换
            if "carbon_reduction" in func or "carbon" in func:
                scale = 1.0
                unit = "万吨 CO₂"

            elif "electricity_generation" in func or "generation" in func:
                scale = 1e-6
                unit = "GWh"

            elif "installed_capacity" in func or "capacity" in func:
                # 原始装机容量单位为kW
                scale = 1e-6
                unit = "GW"

            elif (
                "roof_area_suitable_for_pv_layout" in func
                or "estimated_installable_pv_panel_area" in func
                or "installable_pv_panel_area" in func
            ):
                # 原始面积单位为m²
                scale = 1e-6
                unit = "km²"

            else:
                # 倾角、辐照量等保留原始数值和单位
                scale = 1.0

            add_numeric_metric(
                label, unit, output, scale,
                (sc, sbg, sbd), path_index
            )

    # =====================================================
    # 4. 按指标分别检测异常值
    # =====================================================

    for group in metric_groups.values():

        if group["type"] != "numeric":
            continue

        items = group["items"]
        values = [item["display_value"] for item in items]

        flags = detect_outliers(values) if values else []

        group["outlier_flags"] = flags

        for item, flag in zip(items, flags):
            if flag:
                path_outlier_flags[item["path_index"]] = True

    # =====================================================
    # 5. 开始生成HTML
    # =====================================================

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

    # =====================================================
    # 6. 顶部查询节点
    # =====================================================

    H.append('<div>')
    H.append(
        f'<div style="background:#F1F5F9; border:2px solid #CBD5E1; border-radius:10px; '
        f'display:inline-block; padding:14px 44px; font-size:25px; font-weight:700;">'
        f'{query}</div>'
    )
    H.append('</div>')

    # =====================================================
    # 7. 扇出箭头
    # =====================================================

    total_w = n * col_w
    centers = [col_w // 2 + i * col_w for i in range(n)]
    mid = total_w // 2

    H.append('<div>')
    H.append(f'<svg width="{total_w}" height="64" viewBox="0 0 {total_w} 64">')
    H.append(
        f'<line x1="{mid}" y1="0" x2="{mid}" y2="18" '
        f'stroke="#818CF8" stroke-width="2.5"/>'
    )
    H.append(
        f'<line x1="{centers[0]}" y1="18" x2="{centers[-1]}" y2="18" '
        f'stroke="#aaa" stroke-width="1.6" stroke-dasharray="6,5"/>'
    )

    for i, cx in enumerate(centers):
        c = COLORS[i % len(COLORS)]
        H.append(
            f'<path d="M{cx} 18 L{cx} 52 M{cx-7} 43 L{cx} 54 L{cx+7} 43" '
            f'stroke="{c}" stroke-width="2.5" fill="none" stroke-linecap="round"/>'
        )

    H.append('</svg>')
    H.append('</div>')

    # =====================================================
    # 8. 各路径并排展示
    # =====================================================

    H.append('<div class="paths-wrap">')

    for i, path in enumerate(paths):

        c = COLORS[i % len(COLORS)]
        bg = COLOR_BG[i % len(COLOR_BG)]
        border = COLOR_BORDER[i % len(COLOR_BORDER)]

        path_num = path[0].get("path_num") if path else None
        label = f"路径 {path_num}" if path_num is not None else f"路径 {i+1}"

        is_outlier = path_outlier_flags.get(i, False)

        header_bg = "#FEF2F2" if is_outlier else bg
        header_bd = "#DC2626" if is_outlier else c

        outlier_tip = (
            '<div style="font-size:15px; color:#DC2626; margin-top:3px;">'
            '⚠️ 数值异常，请核查单位</div>'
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

            H.append(
                '<div style="display:flex; justify-content:center; padding:8px 0;">'
            )
            H.append(_arrow(c))
            H.append('</div>')

            H.extend(
                _render_call(call, c, bg, border, is_last=is_last)
            )

        H.append('</div>')

    H.append('</div>')

    # =====================================================
    # 9. 汇聚箭头
    # =====================================================

    H.append('<div>')
    H.append(f'<svg width="{total_w}" height="64" viewBox="0 0 {total_w} 64">')

    for i, cx in enumerate(centers):
        c = COLORS[i % len(COLORS)]
        H.append(
            f'<path d="M{cx} 0 L{cx} 18" '
            f'stroke="{c}" stroke-width="2.5" fill="none"/>'
        )

    H.append(
        f'<line x1="{centers[0]}" y1="18" x2="{centers[-1]}" y2="18" '
        f'stroke="#94A3B8" stroke-width="1.6" stroke-dasharray="6,5"/>'
    )

    rs_sc = "#059669"

    if result_calls:
        _, _, rs_sc, _, _ = infer_result_meta(result_calls[0])

    H.append(
        f'<path d="M{mid} 18 L{mid} 48 M{mid-7} 40 L{mid} 50 L{mid+7} 40" '
        f'stroke="{rs_sc}" stroke-width="3" fill="none" stroke-linecap="round"/>'
    )

    H.append('</svg>')
    H.append('</div>')

    # =====================================================
    # 10. 底部汇总：每种指标独立展示
    # =====================================================

    for group in metric_groups.values():

        label = group["label"]
        unit = group["unit"]
        sc, sbg, sbd = group["colors"]

        H.append('<div style="margin-top:14px;">')

        H.append(
            f'<div style="background:{sbg}; border:3px solid {sbd}; '
            f'border-radius:14px; display:inline-block; padding:22px 45px; '
            f'text-align:center; min-width:480px;">'
        )

        # -------------------------------------------------
        # A. 布尔值：统计可行与不可行数量
        # -------------------------------------------------

        if group["type"] == "bool":

            items = group["items"]

            true_count = sum(1 for item in items if item["value"] is True)
            false_count = sum(1 for item in items if item["value"] is False)

            H.append(
                f'<div style="font-size:20px; font-weight:700; color:{sc};">'
                f'{len(items)} 条路径汇总（{label}）</div>'
            )

            H.append(
                f'<div style="font-size:27px; font-weight:800; color:{sc}; '
                f'margin:10px 0;">'
                f'可行：{true_count} 条'
                f'　·　不可行：{false_count} 条'
                f'</div>'
            )

        # -------------------------------------------------
        # B. 数值：均值、最小值、最大值
        # -------------------------------------------------

        else:

            items = group["items"]
            flags = group.get("outlier_flags", [])

            valid_values = [
                item["display_value"]
                for item, flag in zip(items, flags)
                if not flag
            ]

            n_outlier = sum(flags)

            if valid_values:

                avg = sum(valid_values) / len(valid_values)
                mn = min(valid_values)
                mx = max(valid_values)

                H.append(
                    f'<div style="font-size:20px; font-weight:700; color:{sc};">'
                    f'{len(valid_values)} 条有效路径汇总（{label}）</div>'
                )

                H.append(
                    f'<div style="font-size:35px; font-weight:800; color:{sc}; '
                    f'margin:8px 0 5px;">'
                    f'均值：{avg:,.2f} {unit}</div>'
                )

                H.append(
                    f'<div style="font-size:20px; color:{sc}; opacity:.75;">'
                    f'范围：{mn:,.2f} ~ {mx:,.2f} {unit}</div>'
                )

            else:
                H.append(
                    f'<div style="font-size:20px; font-weight:700; color:{sc};">'
                    f'{label}：没有可用于汇总的有效数值</div>'
                )

            if n_outlier > 0:
                H.append(
                    f'<div style="font-size:16px; color:#DC2626; margin-top:5px;">'
                    f'⚠️ 已排除 {n_outlier} 条异常结果'
                    f'（数值偏差 &gt;50×中位数）</div>'
                )

        H.append('</div>')
        H.append('</div>')

    # =====================================================
    # 11. 输出HTML
    # =====================================================

    H.append('</div>')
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
