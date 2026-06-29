"""
LCOE查询函数封装
从Excel估算表查询平准化度电成本（线性插值）
Generated at: 2025-02-19
"""

from src.utils.calculator_base import register_operator, register_name_mapping
from typing import Union
import os

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(CURRENT_DIR, '..', 'data', 'basic')
LCOE_EXCEL_PATH = os.path.join(DATA_DIR, '2024年分布式光伏发电系统LCOE估算.xlsx')


def _linear_interpolate(x_list: list, y_list: list, x: float) -> float:
    """对有序数据列表做线性插值（支持端点外推）"""
    if x in x_list:
        return y_list[x_list.index(x)]

    for i in range(len(x_list) - 1):
        if x_list[i] <= x <= x_list[i + 1]:
            x0, x1 = x_list[i], x_list[i + 1]
            y0, y1 = y_list[i], y_list[i + 1]
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)

    if x < x_list[0]:
        x0, x1 = x_list[0], x_list[1]
        y0, y1 = y_list[0], y_list[1]
        return y0 + (y1 - y0) * (x - x0) / (x1 - x0)

    x0, x1 = x_list[-2], x_list[-1]
    y0, y1 = y_list[-2], y_list[-1]
    return y0 + (y1 - y0) * (x - x0) / (x1 - x0)


@register_operator
def query_lcoe(annual_effective_hours: float) -> Union[float, None]:
    """
    LCOE查询函数

    功能描述：
    根据年有效利用小时数，从LCOE估算Excel中线性插值查询平准化度电成本。
    超出表格范围时进行线性外推并打印警告，仍返回结果。

    参数说明：
        annual_effective_hours: 年有效利用小时数，单位：h（必需参数）

    返回值说明：
        lcoe: 平准化度电成本，单位：元/kWh；读取失败返回 None
    """
    import openpyxl

    print(f"📊 接收到参数: 年有效利用小时数={annual_effective_hours}h")

    wb = openpyxl.load_workbook(LCOE_EXCEL_PATH, read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]

    hours_list = []
    lcoe_list  = []

    for row in ws.iter_rows(min_row=2, max_row=ws.max_row, values_only=True):
        h, lcoe = row[0], row[1]
        if h is not None and lcoe is not None and isinstance(h, (int, float)):
            hours_list.append(float(h))
            lcoe_list.append(float(lcoe))
    wb.close()

    if not hours_list:
        print("❌ LCOE估算Excel中未读取到有效数据")
        return None

    pairs        = sorted(zip(hours_list, lcoe_list), key=lambda x: x[0])
    hours_sorted = [p[0] for p in pairs]
    lcoe_sorted  = [p[1] for p in pairs]

    h_min, h_max = hours_sorted[0], hours_sorted[-1]

    if annual_effective_hours < h_min:
        print(f"⚠️  年有效利用小时数 {annual_effective_hours:.1f}h 低于表格最小值 {h_min}h，将进行线性外推，结果仅供参考")
    elif annual_effective_hours > h_max:
        print(f"⚠️  年有效利用小时数 {annual_effective_hours:.1f}h 高于表格最大值 {h_max}h，将进行线性外推，结果仅供参考")

    lcoe = _linear_interpolate(hours_sorted, lcoe_sorted, annual_effective_hours)

    # print(f"✓ 查询成功: 年有效利用小时数={annual_effective_hours:.1f}h → LCOE={lcoe:.4f} 元/kWh")
    return lcoe


# 注册函数名称映射
register_name_mapping(
    "query_lcoe",
    "query_lcoe"
)
