"""
光伏组件参数查询函数

数据源：《屋顶光伏组件选型库.xlsx》

输入参数（2个，均为可选项）：
    pv_cell_brand: 用户主动指定时用于筛选组件品牌；未指定时不要求输入
    pv_module_model: 用户主动指定时用于筛选组件型号；未指定时不要求输入

输出参数（4个）：
    pv_module_conversion_efficiency: 组件转换效率（小数）
    pv_module_rated_power:           组件额定功率（W）
    pv_module_width:                 组件宽度（m）
    pv_module_length:                组件长度（m）

匹配规则：
    1. 品牌和型号均由用户提供：按品牌+型号匹配；
    2. 只提供品牌：只按品牌匹配；若对应多条记录，则报错提示候选型号；
    3. 只提供型号：只按型号匹配；若对应多条记录，则报错提示候选品牌；
    4. 两者均未提供：自动使用默认组件“晶科 / Tiger Neo 54HL4M-BDV”，不要求用户输入。

    两个输入参数使用内部默认标记，以便路径调度器将其识别为非必填参数。

组件品牌和型号仅作为输入条件，不加入返回字典。
"""

from src.utils.calculator_base import register_operator, register_name_mapping
from typing import Optional
import openpyxl
import os


# 选型库文件名：放在项目 data/basic 目录下
MODULE_LIB_FILENAME = "屋顶光伏组件选型库.xlsx"

# 当前选型库列位置（从1开始）：
# A品牌、B型号、C标称功率(W)、D转换效率(%)、E长(mm)、F宽(mm)
COL_BRAND = 1
COL_MODEL = 2
COL_POWER = 3
COL_EFFICIENCY = 4
COL_LENGTH = 5
COL_WIDTH = 6

# 默认组件：只在用户没有提供品牌和型号时使用
DEFAULT_BRAND = "晶科"
DEFAULT_MODEL = "Tiger Neo 54HL4M-BDV"

# ===== 1124修改 开始：将组件品牌/型号标记为非必填参数 =====
# 该标记用于路径/参数元数据：有非空默认值，但不代表真实品牌或型号。
# 算子执行时会将其转换为 None；若两项均未被用户指定，则采用 DEFAULT_BRAND + DEFAULT_MODEL。
# 需要将该值同步写入 Neo4j 对应参数节点的“参数默认值”属性。
DEFAULT_INPUT_SENTINEL = "__AUTO_DEFAULT_PV_MODULE__"
# ===== 1124修改 结束 =====
# 执行元数据记录 =====
EXECUTION_METADATA = {}

# 常见英文品牌名称映射到选型库中的品牌名称
BRAND_ALIASES = {
    "jinko": "晶科",
    "jinko solar": "晶科",
    "longi": "隆基",
    "longi solar": "隆基",
    "ja solar": "晶澳",
    "jasolar": "晶澳",
    "aiko": "爱旭",
    "aiko solar": "爱旭",
}


def _resolve_excel_path(preferred_path: str) -> str:
    """
    定位选型库 Excel：
      1. 优先使用约定路径；
      2. 不存在时，在同一目录扫描文件名含“选型库”的 .xlsx 文件。
    """
    if os.path.exists(preferred_path):
        return preferred_path

    data_dir = os.path.dirname(preferred_path)
    if os.path.isdir(data_dir):
        for name in sorted(os.listdir(data_dir)):
            if (
                name.lower().endswith(".xlsx")
                and "选型库" in name
                and not name.startswith("~$")
            ):
                return os.path.join(data_dir, name)

    raise FileNotFoundError(
        f"找不到屋顶光伏组件选型库 Excel：{preferred_path}"
    )


def _to_number(value):
    """将 Excel 单元格转换为浮点数；空值或非数值返回 None。"""
    if value is None or value == "":
        return None

    if isinstance(value, (int, float)):
        return float(value)

    text = str(value).strip().replace(",", "")
    if text in {"-", "—", "–"}:
        return None

    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _normalize_text(value: Optional[str]) -> str:
    """用于品牌和型号匹配的轻量标准化，不改变原始显示值。"""
    if value is None:
        return ""

    text = str(value).strip().casefold()
    text = text.replace("－", "-").replace("–", "-").replace("—", "-")
    return "".join(text.split())


def _load_pv_module_database(excel_path: str) -> list:
    """
    读取选型库。

    当前表结构：
        A：品牌
        B：型号
        C：标称功率（W）
        D：转换效率（%）
        E：长（mm）
        F：宽（mm）

    只读取品牌、型号及四项必要参数，不读取其他分类字段。
    """
    if not os.path.exists(excel_path):
        raise FileNotFoundError(f"找不到 Excel 文件：{excel_path}")

    workbook = openpyxl.load_workbook(excel_path, data_only=True)
    worksheet = workbook.active

    database = []

    try:
        for row_index in range(2, worksheet.max_row + 1):
            brand = worksheet.cell(row_index, COL_BRAND).value
            model = worksheet.cell(row_index, COL_MODEL).value

            # 空行跳过
            if brand is None or model is None:
                continue

            record = {
                "品牌": str(brand).strip(),
                "型号": str(model).strip(),
                "额定功率": _to_number(
                    worksheet.cell(row_index, COL_POWER).value
                ),
                "转换效率": _to_number(
                    worksheet.cell(row_index, COL_EFFICIENCY).value
                ),
                "长": _to_number(
                    worksheet.cell(row_index, COL_LENGTH).value
                ),
                "宽": _to_number(
                    worksheet.cell(row_index, COL_WIDTH).value
                ),
            }

            # 四项输出参数必须完整
            if any(
                record[key] is None
                for key in ("额定功率", "转换效率", "长", "宽")
            ):
                continue

            database.append(record)
    finally:
        workbook.close()

    if not database:
        raise ValueError("选型库中没有读取到包含完整参数的组件记录。")

    return database


# ===== 1124修改 开始：识别未由用户指定的可选输入 =====
def _normalize_optional_input(value: Optional[str]) -> Optional[str]:
    """将内部默认标记、None 或空字符串统一转换为 None。"""
    if value is None:
        return None

    normalized = str(value).strip()
    if not normalized or normalized == DEFAULT_INPUT_SENTINEL:
        return None

    return normalized
# ===== 1124修改 结束 =====


def _normalize_brand(brand: Optional[str]) -> str:
    """支持中文品牌名及常见英文品牌名。"""
    normalized = _normalize_text(brand)
    if not normalized:
        return ""

    alias = BRAND_ALIASES.get(normalized)
    if alias:
        return _normalize_text(alias)

    return normalized


def _field_matches(query: str, candidate: str) -> bool:
    """
    品牌/型号匹配：
    优先标准化后完全一致；其次允许一方包含另一方，
    便于用户输入完整型号或型号中的核心部分。
    """
    if not query or not candidate:
        return False

    return query == candidate or query in candidate or candidate in query


def _match_pv_module(
    pv_cell_brand: Optional[str],
    pv_module_model: Optional[str],
    rows: list,
) -> dict:
    """根据品牌和型号匹配唯一组件记录。"""

    brand_query = _normalize_brand(pv_cell_brand)
    model_query = _normalize_text(pv_module_model)

    # 两个输入均为空时，使用明确的默认组件
    if not brand_query and not model_query:
        brand_query = _normalize_brand(DEFAULT_BRAND)
        model_query = _normalize_text(DEFAULT_MODEL)

    candidates = []

    for record in rows:
        record_brand = _normalize_brand(record["品牌"])
        record_model = _normalize_text(record["型号"])

        brand_ok = (
            not brand_query
            or _field_matches(brand_query, record_brand)
        )
        model_ok = (
            not model_query
            or _field_matches(model_query, record_model)
        )

        if brand_ok and model_ok:
            candidates.append(record)

    if not candidates:
        available = [
            f'{record["品牌"]} {record["型号"]}'
            for record in rows
        ]
        raise ValueError(
            "未能在组件选型库中找到匹配记录。"
            f"输入品牌={pv_cell_brand!r}，型号={pv_module_model!r}。"
            f"当前可选组件：{'；'.join(available)}"
        )

    if len(candidates) > 1:
        available = [
            f'{record["品牌"]} {record["型号"]}'
            for record in candidates
        ]

        if brand_query and not model_query:
            reason = "该品牌对应多个型号，请同时指定 pv_module_model。"
        elif model_query and not brand_query:
            reason = "该型号匹配到多个品牌，请同时指定 pv_cell_brand。"
        else:
            reason = "品牌和型号仍不能唯一确定组件，请提供更完整的型号。"

        raise ValueError(
            f"{reason} 候选记录：{'；'.join(available)}"
        )

    return candidates[0]


@register_operator
def query_pv_module_parameters(
    pv_cell_brand: Optional[str] = DEFAULT_INPUT_SENTINEL,
    pv_module_model: Optional[str] = DEFAULT_INPUT_SENTINEL,
) -> dict:
    """
    查询组件参数。品牌和型号均为可选输入，用户不提供时不要求输入。

    输入参数：
        pv_cell_brand:
            用户主动指定的组件品牌，例如“晶科”“隆基”“晶澳”“爱旭”，
            也支持 Jinko、LONGi、JA Solar、AIKO 等常见英文名称。
            未指定时使用内部默认标记，不参与品牌筛选。

        pv_module_model:
            用户主动指定的组件型号，例如：
            “Tiger Neo 54HL4M-BDV”
            “LR5-72HGD”
            “JAM72D42 LB”
            “AIKO-A470-MCE54Mw”。
            未指定时使用内部默认标记，不参与型号筛选。

        两个参数均未由用户指定时，自动使用默认组件：
        晶科 / Tiger Neo 54HL4M-BDV。
        只指定其中一项时，仅按用户指定的这一项筛选，不自动补入另一项默认值。

    返回值（固定4个）：
        pv_module_conversion_efficiency:
            单块组件转换效率，小数形式，例如 0.2226。

        pv_module_rated_power:
            单块组件额定功率，单位 W。

        pv_module_width:
            单块组件宽度，单位 m。

        pv_module_length:
            单块组件长度，单位 m。

    注意：
        品牌和型号仅用于查询，不加入返回字典；
        转换效率由选型库百分数除以100；
        长、宽由选型库 mm 换算为 m。
    """
    global EXECUTION_METADATA
    EXECUTION_METADATA = {}
    # ===== 1124修改 开始：默认参数不再要求用户输入 =====
    # 将路径调度器传入的内部默认标记转换为 None。
    # 若用户在查询中明确提供了品牌或型号，则保留其输入值。
    requested_brand = _normalize_optional_input(pv_cell_brand)
    requested_model = _normalize_optional_input(pv_module_model)
    # ===== 1124修改 结束 =====

    print("📊 光伏组件参数查询")
    print(f"   用户指定品牌：{requested_brand or '未指定'}")
    print(f"   用户指定型号：{requested_model or '未指定'}")
    if requested_brand is None and requested_model is None:
        print(f"   自动采用默认组件：{DEFAULT_BRAND} / {DEFAULT_MODEL}")

    # 选型库位于项目 data/basic 目录
    script_dir = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "..",
        "data",
        "basic",
    )
    preferred_path = os.path.join(
        script_dir,
        MODULE_LIB_FILENAME,
    )
    excel_path = _resolve_excel_path(preferred_path)

    try:
        rows = _load_pv_module_database(excel_path)
    except Exception as exc:
        raise RuntimeError(f"加载组件选型库失败：{exc}") from exc

    module = _match_pv_module(
        pv_cell_brand=requested_brand,
        pv_module_model=requested_model,
        rows=rows,
    )
    # 记录实际选中的组件信息 =====
    if requested_brand is None and requested_model is None:
        selection_mode = "default"
    elif requested_brand is not None and requested_model is not None:
        selection_mode = "brand_and_model"
    elif requested_brand is not None:
        selection_mode = "brand_only"
    else:
        selection_mode = "model_only"

    EXECUTION_METADATA = {
        "pv_module_selection": {
            "brand": module["品牌"],
            "model": module["型号"],
            "requested_brand": requested_brand,
            "requested_model": requested_model,
            "selection_mode": selection_mode,
        }
    }
    # ===== 1124修改结束 =====
    print(f"✓ 匹配组件：{module['品牌']} {module['型号']}")
    print(
        "✓ 组件参数："
        f"效率={module['转换效率']}%，"
        f"功率={module['额定功率']} W，"
        f"长={module['长']} mm，"
        f"宽={module['宽']} mm"
    )

    # 转换效率：百分数 -> 小数
    efficiency = module["转换效率"] / 100.0

    # 尺寸：mm -> m，与下游算子接口保持一致
    width_m = module["宽"] / 1000.0
    length_m = module["长"] / 1000.0

    # 返回结构保持原有4个字段，不返回品牌和型号
    result = {
        "pv_module_conversion_efficiency": efficiency,
        "pv_module_rated_power": module["额定功率"],
        "pv_module_width": width_m,
        "pv_module_length": length_m,
    }

    return result


# 注册函数名称映射，保持原有算子调用名称不变
register_name_mapping(
    "query_pv_module_parameters",
    "query_pv_module_parameters",
)
