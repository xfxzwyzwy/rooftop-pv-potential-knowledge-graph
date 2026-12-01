# test_intent_100_questions_1125_3rounds.py
# 1125修改：在原100题意图识别测试基础上，增加建筑功能类型、组件品牌/型号测试，
# 并将整套测试连续独立运行3轮，汇总准确度与跨轮稳定性。
#
# 测试范围：
# 1. 调用主线相同的 TargetKeywordMatcher.find_best_matches()
# 2. 调用主线相同的 normalize_keyword_map()
# 3. 将识别结果与 Excel 中的标准答案逐题比较
# 4. 每轮重新初始化 matcher，连续运行3轮
#
# 不执行路径生成、算子执行及后续计算。
#
# 使用方法：
# 1. 将本文件放在 Pipeline 项目根目录（与 config.py 同级）
# 2. 将“光伏意图识别测试集_更新版.xlsx”放在本 Python 文件同一目录
# 3. 运行：python test_intent_100_questions_1125_3rounds.py

import os
import json
import traceback
from collections import Counter

from openpyxl import load_workbook, Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from config import get_config
from src.KGApplicationSteps.step1_keyword_matching import create_keyword_matcher
from src.utils.keyword_preprocessor import normalize_keyword_map


# ============================================================
# 1. 文件路径与测试设置
# ============================================================

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

TEST_FILE = os.path.join(
    BASE_DIR,
    "光伏意图识别测试集.xlsx"
)

OUTPUT_DIR = os.path.join(BASE_DIR, "output")
RESULT_FILE = os.path.join(
    OUTPUT_DIR,
    "光伏意图识别测试集_三轮稳定性结果.xlsx"
)
JSON_FILE = os.path.join(
    OUTPUT_DIR,
    "光伏意图识别测试集_三轮稳定性结果.json"
)

TOP_K = 3
ROUND_COUNT = 3
SHEET_NAME = "第三版测试题"


# ============================================================
# 2. 辅助函数
# ============================================================

def parse_json_dict(value, field_name, row_number):
    """读取 Excel 单元格中的 JSON 字典。"""
    if value is None or str(value).strip() == "":
        return {}

    try:
        data = json.loads(value) if isinstance(value, str) else value
        if not isinstance(data, dict):
            raise ValueError("标准答案必须是 JSON 对象")
        return data
    except Exception as exc:
        raise ValueError(
            f"Excel 第 {row_number} 行的“{field_name}”无法解析：{exc}"
        )


def clean_value(value):
    """统一比较值的基本格式，不擅自进行单位换算或语义改写。"""
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value).strip()


def load_test_cases(path):
    """读取四列表格：测试问题、唯一目标参数、规范化条件参数、测试类别。"""
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"找不到测试集文件：{path}\n"
            "请将“光伏意图识别测试集_更新版.xlsx”放在本 Python 文件同一目录。"
        )

    wb = load_workbook(path, data_only=True)
    if SHEET_NAME not in wb.sheetnames:
        raise ValueError(
            f"测试集缺少工作表“{SHEET_NAME}”，"
            f"当前工作表为：{wb.sheetnames}"
        )

    ws = wb[SHEET_NAME]
    headers = [cell.value for cell in ws[1]]
    header_index = {name: idx for idx, name in enumerate(headers)}

    required = [
        "测试问题",
        "唯一目标参数",
        "条件参数（标准答案，已规范化）",
        "测试类别",
    ]
    missing = [name for name in required if name not in header_index]
    if missing:
        raise ValueError(f"Excel 测试集缺少必要列：{missing}")

    cases = []
    for excel_row in range(2, ws.max_row + 1):
        query = ws.cell(excel_row, header_index["测试问题"] + 1).value
        if query is None or str(query).strip() == "":
            continue

        target = ws.cell(
            excel_row, header_index["唯一目标参数"] + 1
        ).value
        category = ws.cell(
            excel_row, header_index["测试类别"] + 1
        ).value
        expected_conditions = parse_json_dict(
            ws.cell(
                excel_row,
                header_index["条件参数（标准答案，已规范化）"] + 1
            ).value,
            "条件参数（标准答案，已规范化）",
            excel_row
        )

        if target is None or str(target).strip() == "":
            raise ValueError(f"Excel 第 {excel_row} 行缺少唯一目标参数")
        if category is None or str(category).strip() == "":
            raise ValueError(f"Excel 第 {excel_row} 行缺少测试类别")

        cases.append({
            "编号": f"Q{len(cases) + 1:03d}",
            "测试类别": str(category).strip(),
            "测试问题": str(query).strip(),
            "标准目标参数": str(target).strip(),
            # 标准答案已按知识图谱规范单位填写，直接比较
            "标准条件参数": expected_conditions,
        })

    wb.close()
    return cases


def compare_conditions(expected, predicted):
    """
    按参数键和值进行严格比较：
    - 正确：键和值均一致
    - 漏识别：标准答案有、模型没有
    - 多识别：模型有、标准答案没有
    - 值错误：键相同但值不同
    """
    expected = {str(k): clean_value(v) for k, v in expected.items()}
    predicted = {str(k): clean_value(v) for k, v in predicted.items()}

    correct = {}
    missing = {}
    extra = {}
    wrong_value = {}

    for key, expected_value in expected.items():
        if key not in predicted:
            missing[key] = expected_value
        elif predicted[key] == expected_value:
            correct[key] = expected_value
        else:
            wrong_value[key] = {
                "标准值": expected_value,
                "识别值": predicted[key]
            }

    for key, predicted_value in predicted.items():
        if key not in expected:
            extra[key] = predicted_value

    return correct, missing, extra, wrong_value


def json_text(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True)


# ============================================================
# 3. 单题测试
# ============================================================

def run_one_case(matcher, case):
    query = case["测试问题"]

    result = matcher.find_best_matches(query, top_k=TOP_K)

    if not result.get("success"):
        return {
            **case,
            "运行状态": "识别失败",
            "识别目标关键词": [],
            "Top1匹配参数": "",
            "Top1相似度": "",
            "Top3匹配结果": [],
            "Top1目标匹配": False,
            "Top3目标命中": False,
            "目标参数排名": "",
            "识别条件参数_原始": {},
            "识别条件参数_标准化": {},
            "条件正确": {},
            "条件漏识别": case["标准条件参数"],
            "条件多识别": {},
            "条件值错误": {},
            "条件完全正确": False,
            "错误信息": result.get("error", "未知错误"),
        }

    raw_conditions = result.get("condition_keyword_map", {}) or {}

    # 与主线 KeywordMatchingStep.execute() 使用相同的条件参数标准化逻辑
    normalized_conditions = normalize_keyword_map(raw_conditions) or {}

    matches = result.get("best_matches", []) or []
    top1_name = matches[0].get("parameter_name", "") if matches else ""
    top1_score = matches[0].get("similarity_score", "") if matches else ""

    expected_target = case["标准目标参数"]
    target_rank = ""
    for rank, match in enumerate(matches, start=1):
        if match.get("parameter_name") == expected_target:
            target_rank = rank
            break

    top1_correct = (top1_name == expected_target)
    top3_hit = bool(target_rank)

    correct, missing, extra, wrong_value = compare_conditions(
        case["标准条件参数"],
        normalized_conditions
    )

    conditions_exact = not missing and not extra and not wrong_value

    return {
        **case,
        "运行状态": "成功",
        "识别目标关键词": result.get("target_keywords", []),
        "Top1匹配参数": top1_name,
        "Top1相似度": top1_score,
        "Top3匹配结果": matches,
        "Top1目标匹配": top1_correct,
        "Top3目标命中": top3_hit,
        "目标参数排名": target_rank,
        "识别条件参数_原始": raw_conditions,
        "识别条件参数_标准化": normalized_conditions,
        "条件正确": correct,
        "条件漏识别": missing,
        "条件多识别": extra,
        "条件值错误": wrong_value,
        "条件完全正确": conditions_exact,
        "错误信息": "",
    }


def make_exception_result(case, exc):
    return {
        **case,
        "运行状态": "异常",
        "识别目标关键词": [],
        "Top1匹配参数": "",
        "Top1相似度": "",
        "Top3匹配结果": [],
        "Top1目标匹配": False,
        "Top3目标命中": False,
        "目标参数排名": "",
        "识别条件参数_原始": {},
        "识别条件参数_标准化": {},
        "条件正确": {},
        "条件漏识别": case["标准条件参数"],
        "条件多识别": {},
        "条件值错误": {},
        "条件完全正确": False,
        "错误信息": f"{type(exc).__name__}: {exc}",
    }


# ============================================================
# 4. 三轮指标与稳定性计算
# ============================================================

def calculate_metrics(results):
    total = len(results)
    success = sum(r.get("运行状态") == "成功" for r in results)
    top1 = sum(bool(r.get("Top1目标匹配")) for r in results)
    top3 = sum(bool(r.get("Top3目标命中")) for r in results)
    cond_exact = sum(bool(r.get("条件完全正确")) for r in results)

    return {
        "测试题总数": total,
        "运行成功": success,
        "运行成功率": success / total if total else 0,
        "Top1正确": top1,
        "Top1准确率": top1 / total if total else 0,
        "Top3命中": top3,
        "Top3命中率": top3 / total if total else 0,
        "条件完全正确": cond_exact,
        "条件完全正确率": cond_exact / total if total else 0,
    }


def build_stability_rows(cases, round_results):
    """按题目比较三轮结果；将输出一致性与三轮均正确分开统计。"""
    maps = [
        {r["编号"]: r for r in one_round}
        for one_round in round_results
    ]

    stability_rows = []
    for case in cases:
        qid = case["编号"]
        per_round = [m[qid] for m in maps]

        top1_values = [str(r.get("Top1匹配参数", "")) for r in per_round]
        condition_values = [
            json_text(r.get("识别条件参数_标准化", {}))
            for r in per_round
        ]

        top1_consistent = len(set(top1_values)) == 1
        conditions_consistent = len(set(condition_values)) == 1
        top1_all_correct = all(bool(r.get("Top1目标匹配")) for r in per_round)
        top3_all_hit = all(bool(r.get("Top3目标命中")) for r in per_round)
        conditions_all_correct = all(
            bool(r.get("条件完全正确")) for r in per_round
        )

        row = {
            "编号": qid,
            "测试类别": case["测试类别"],
            "测试问题": case["测试问题"],
            "标准目标参数": case["标准目标参数"],
            "标准条件参数": json_text(case["标准条件参数"]),
        }

        for round_index, result in enumerate(per_round, start=1):
            row[f"第{round_index}轮Top1"] = result.get("Top1匹配参数", "")
            row[f"第{round_index}轮Top1正确"] = "是" if result.get("Top1目标匹配") else "否"
            row[f"第{round_index}轮Top3命中"] = "是" if result.get("Top3目标命中") else "否"
            row[f"第{round_index}轮条件识别"] = json_text(
                result.get("识别条件参数_标准化", {})
            )
            row[f"第{round_index}轮条件完全正确"] = (
                "是" if result.get("条件完全正确") else "否"
            )

        row["Top1三轮一致"] = "是" if top1_consistent else "否"
        row["条件结果三轮一致"] = "是" if conditions_consistent else "否"
        row["Top1三轮均正确"] = "是" if top1_all_correct else "否"
        row["Top3三轮均命中"] = "是" if top3_all_hit else "否"
        row["条件三轮均正确"] = "是" if conditions_all_correct else "否"
        row["三轮均稳定且正确"] = (
            "是" if top1_all_correct and conditions_all_correct else "否"
        )

        stability_rows.append(row)

    return stability_rows


def calculate_stability_metrics(stability_rows):
    total = len(stability_rows)

    def count_yes(key):
        return sum(row.get(key) == "是" for row in stability_rows)

    metrics = [
        ("Top1识别结果三轮一致", count_yes("Top1三轮一致")),
        ("条件参数结果三轮一致", count_yes("条件结果三轮一致")),
        ("Top1三轮均正确", count_yes("Top1三轮均正确")),
        ("Top3三轮均命中", count_yes("Top3三轮均命中")),
        ("条件参数三轮均正确", count_yes("条件三轮均正确")),
        ("目标参数与条件参数三轮均稳定且正确", count_yes("三轮均稳定且正确")),
    ]

    return [
        {
            "稳定性指标": name,
            "题数": count,
            "比例": count / total if total else 0,
        }
        for name, count in metrics
    ]


# ============================================================
# 5. Excel 报告
# ============================================================

DETAIL_HEADERS = [
    "编号", "测试类别", "测试问题",
    "标准目标参数", "识别目标关键词",
    "Top1匹配参数", "Top1相似度",
    "目标参数排名", "Top1目标匹配", "Top3目标命中",
    "标准条件参数", "识别条件参数（原始）",
    "识别条件参数（标准化）",
    "条件正确", "条件漏识别", "条件多识别", "条件值错误",
    "条件完全正确", "运行状态", "错误信息"
]


def append_detail_sheet(wb, sheet_name, results):
    ws = wb.create_sheet(sheet_name)
    ws.append(DETAIL_HEADERS)

    for r in results:
        ws.append([
            r.get("编号"),
            r.get("测试类别"),
            r.get("测试问题"),
            r.get("标准目标参数"),
            json_text(r.get("识别目标关键词", [])),
            r.get("Top1匹配参数", ""),
            r.get("Top1相似度", ""),
            r.get("目标参数排名", ""),
            "是" if r.get("Top1目标匹配") else "否",
            "是" if r.get("Top3目标命中") else "否",
            json_text(r.get("标准条件参数", {})),
            json_text(r.get("识别条件参数_原始", {})),
            json_text(r.get("识别条件参数_标准化", {})),
            json_text(r.get("条件正确", {})),
            json_text(r.get("条件漏识别", {})),
            json_text(r.get("条件多识别", {})),
            json_text(r.get("条件值错误", {})),
            "是" if r.get("条件完全正确") else "否",
            r.get("运行状态"),
            r.get("错误信息", "")
        ])

    widths = [10, 30, 72, 42, 36, 38, 14, 14, 14, 14,
              48, 48, 48, 40, 40, 40, 40, 16, 14, 45]
    style_sheet(ws, widths, row_height=55)
    return ws


def append_stability_sheet(wb, stability_rows):
    ws = wb.create_sheet("逐题稳定性")

    headers = [
        "编号", "测试类别", "测试问题", "标准目标参数", "标准条件参数",
        "第1轮Top1", "第1轮Top1正确", "第1轮Top3命中", "第1轮条件识别", "第1轮条件完全正确",
        "第2轮Top1", "第2轮Top1正确", "第2轮Top3命中", "第2轮条件识别", "第2轮条件完全正确",
        "第3轮Top1", "第3轮Top1正确", "第3轮Top3命中", "第3轮条件识别", "第3轮条件完全正确",
        "Top1三轮一致", "条件结果三轮一致",
        "Top1三轮均正确", "Top3三轮均命中",
        "条件三轮均正确", "三轮均稳定且正确"
    ]
    ws.append(headers)

    for row in stability_rows:
        ws.append([row.get(h, "") for h in headers])

    widths = [
        10, 28, 72, 40, 48,
        34, 14, 14, 48, 16,
        34, 14, 14, 48, 16,
        34, 14, 14, 48, 16,
        16, 18, 16, 16, 16, 20
    ]
    style_sheet(ws, widths, row_height=55)
    return ws


def style_sheet(sheet, widths, row_height=32):
    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(color="FFFFFF", bold=True)
    thin = Side(style="thin", color="D9E2F3")

    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions

    for cell in sheet[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(
            horizontal="center", vertical="center", wrap_text=True
        )

    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = Border(bottom=thin)

    sheet.row_dimensions[1].height = 34
    for row_idx in range(2, sheet.max_row + 1):
        sheet.row_dimensions[row_idx].height = row_height

    for idx, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(idx)].width = width


def write_report(round_results, stability_rows, stability_metrics, output_path):
    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    wb = Workbook()
    summary = wb.active
    summary.title = "三轮总体汇总"

    summary.append([
        "轮次", "测试题总数", "运行成功", "运行成功率",
        "Top1正确", "Top1准确率", "Top3命中", "Top3命中率",
        "条件完全正确", "条件完全正确率"
    ])

    round_metrics = []
    for round_index, results in enumerate(round_results, start=1):
        metrics = calculate_metrics(results)
        round_metrics.append(metrics)
        summary.append([
            f"第{round_index}轮",
            metrics["测试题总数"],
            metrics["运行成功"],
            metrics["运行成功率"],
            metrics["Top1正确"],
            metrics["Top1准确率"],
            metrics["Top3命中"],
            metrics["Top3命中率"],
            metrics["条件完全正确"],
            metrics["条件完全正确率"],
        ])

    # 三轮平均
    if round_metrics:
        keys = [
            "测试题总数", "运行成功", "运行成功率",
            "Top1正确", "Top1准确率", "Top3命中",
            "Top3命中率", "条件完全正确", "条件完全正确率"
        ]
        avg = {key: sum(m[key] for m in round_metrics) / len(round_metrics) for key in keys}
        summary.append([
            "三轮平均",
            avg["测试题总数"],
            avg["运行成功"],
            avg["运行成功率"],
            avg["Top1正确"],
            avg["Top1准确率"],
            avg["Top3命中"],
            avg["Top3命中率"],
            avg["条件完全正确"],
            avg["条件完全正确率"],
        ])

    # 三轮合计（300次题目调用）
    all_results = [r for one_round in round_results for r in one_round]
    total_metrics = calculate_metrics(all_results)
    summary.append([
        "三轮合计",
        total_metrics["测试题总数"],
        total_metrics["运行成功"],
        total_metrics["运行成功率"],
        total_metrics["Top1正确"],
        total_metrics["Top1准确率"],
        total_metrics["Top3命中"],
        total_metrics["Top3命中率"],
        total_metrics["条件完全正确"],
        total_metrics["条件完全正确率"],
    ])

    summary.append([])
    summary.append(["跨轮稳定性指标", "稳定题数", "比例"])
    for item in stability_metrics:
        summary.append([
            item["稳定性指标"],
            item["题数"],
            item["比例"]
        ])

    # 每轮分类别统计
    summary.append([])
    summary.append([
        "分类型统计", "轮次", "题数", "Top1正确", "Top1准确率",
        "Top3命中", "Top3命中率", "条件完全正确", "条件完全正确率"
    ])
    for round_index, results in enumerate(round_results, start=1):
        groups = {}
        for r in results:
            groups.setdefault(r.get("测试类别", "未分类"), []).append(r)

        for category, group in groups.items():
            m = calculate_metrics(group)
            summary.append([
                category,
                f"第{round_index}轮",
                m["测试题总数"],
                m["Top1正确"],
                m["Top1准确率"],
                m["Top3命中"],
                m["Top3命中率"],
                m["条件完全正确"],
                m["条件完全正确率"],
            ])

    summary_widths = [34, 18, 16, 18, 16, 18, 16, 18, 20, 22]
    style_sheet(summary, summary_widths, row_height=28)

    # 三轮逐题结果分别保留，便于逐题追溯
    for round_index, results in enumerate(round_results, start=1):
        append_detail_sheet(wb, f"第{round_index}轮逐题结果", results)

    append_stability_sheet(wb, stability_rows)

    wb.save(output_path)


# ============================================================
# 6. 主程序：连续独立运行三轮
# ============================================================

def main():
    print("=" * 76)
    print("光伏意图识别100题测试：三轮准确度与稳定性测试")
    print("=" * 76)

    cases = load_test_cases(TEST_FILE)
    print(f"读取测试题：{len(cases)} 道")
    category_counts = Counter(case["测试类别"] for case in cases)
    print("测试类别分布：")
    for category, count in category_counts.items():
        print(f"  {category}：{count} 道（{count / len(cases):.1%}）")

    round_results = []

    for round_index in range(1, ROUND_COUNT + 1):
        print("\n" + "=" * 76)
        print(f"开始第 {round_index}/{ROUND_COUNT} 轮")
        print("=" * 76)

        # 每一轮重新读取配置并初始化 matcher，避免沿用上一轮 matcher 的内部状态
        config = get_config()
        matcher = create_keyword_matcher(config)

        results = []
        for index, case in enumerate(cases, start=1):
            print("\n" + "-" * 76)
            print(f"[第{round_index}轮 {index}/{len(cases)}] {case['编号']}：{case['测试问题']}")

            try:
                result = run_one_case(matcher, case)
            except Exception as exc:
                traceback.print_exc()
                result = make_exception_result(case, exc)

            results.append(result)

            print(f"目标标准答案：{result['标准目标参数']}")
            print(f"Top1匹配参数：{result.get('Top1匹配参数', '')}")
            print(f"目标参数Top1正确：{result.get('Top1目标匹配', False)}")
            print(f"目标参数Top3命中：{result.get('Top3目标命中', False)}")
            print(f"条件标准答案：{result.get('标准条件参数', {})}")
            print(f"条件识别结果：{result.get('识别条件参数_标准化', {})}")
            print(f"条件全部正确：{result.get('条件完全正确', False)}")

        round_results.append(results)

        metrics = calculate_metrics(results)
        print("\n" + "-" * 76)
        print(f"第 {round_index} 轮汇总")
        print(f"运行成功：{metrics['运行成功']}/{metrics['测试题总数']} ({metrics['运行成功率']:.1%})")
        print(f"目标参数 Top1 正确：{metrics['Top1正确']}/{metrics['测试题总数']} ({metrics['Top1准确率']:.1%})")
        print(f"目标参数 Top3 命中：{metrics['Top3命中']}/{metrics['测试题总数']} ({metrics['Top3命中率']:.1%})")
        print(f"条件参数全部正确：{metrics['条件完全正确']}/{metrics['测试题总数']} ({metrics['条件完全正确率']:.1%})")

    # 汇总跨轮稳定性
    stability_rows = build_stability_rows(cases, round_results)
    stability_metrics = calculate_stability_metrics(stability_rows)

    # 保存 Excel 报告
    write_report(round_results, stability_rows, stability_metrics, RESULT_FILE)

    # 保存完整 JSON，保留三轮每题 Top3 及原始返回内容
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    json_payload = {
        "测试题总数": len(cases),
        "运行轮数": ROUND_COUNT,
        "每轮测试结果": [
            {"轮次": index, "结果": results}
            for index, results in enumerate(round_results, start=1)
        ],
        "逐题稳定性": stability_rows,
        "跨轮稳定性汇总": stability_metrics,
    }
    with open(JSON_FILE, "w", encoding="utf-8") as f:
        json.dump(json_payload, f, ensure_ascii=False, indent=2, default=str)

    print("\n" + "=" * 76)
    print("三轮测试最终汇总")
    print("=" * 76)

    for round_index, results in enumerate(round_results, start=1):
        m = calculate_metrics(results)
        print(
            f"第{round_index}轮："
            f"Top1={m['Top1正确']}/{m['测试题总数']} ({m['Top1准确率']:.1%})；"
            f"Top3={m['Top3命中']}/{m['测试题总数']} ({m['Top3命中率']:.1%})；"
            f"条件全对={m['条件完全正确']}/{m['测试题总数']} "
            f"({m['条件完全正确率']:.1%})"
        )

    print("-" * 76)
    print("跨轮稳定性：")
    for item in stability_metrics:
        print(f"{item['稳定性指标']}：{item['题数']}/{len(cases)} ({item['比例']:.1%})")

    print("-" * 76)
    print(f"总测试调用次数：{len(cases) * ROUND_COUNT}")
    print(f"Excel报告：{RESULT_FILE}")
    print(f"JSON明细：{JSON_FILE}")
    print("=" * 76)


if __name__ == "__main__":
    main()
