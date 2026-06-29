"""
光伏组件参数查询函数
基于2024-2030年光伏电池技术参数汇总表
从Excel文件动态读取数据
Generated at: 2025-01-04
"""

from src.utils.calculator_base import register_operator, register_name_mapping
from typing import Optional
import openpyxl
import os


def _load_pv_database(excel_path: str) -> dict:
    """
    从Excel表格加载光伏组件参数数据库

    参数：
        excel_path: Excel文件路径

    返回：
        字典结构：{电池类型: {效率{年份}, 功率{年份}}}
    """
    if not os.path.exists(excel_path):
        raise FileNotFoundError(f"❌ 找不到Excel文件: {excel_path}")

    wb = openpyxl.load_workbook(excel_path)
    ws = wb.active

    database = {}

    years = ['2024', '2025', '2026', '2027', '2028', '2030']
    # 从第3行开始读取数据（第1行标题，第2行表头）
    for row in range(3, ws.max_row):
        # 读取基本信息
        cell_type = ws.cell(row, 1).value  # A列：电池类型

        # 跳过空行
        if not cell_type:
            continue

        efficiency_dict = {}
        power_dict = {}

        col = 3  # 从C列开始
        for year in years:
            eff = ws.cell(row, col).value
            pow_ = ws.cell(row, col + 1).value
            efficiency_dict[year] = eff if eff not in ['-', None] else None
            power_dict[year] = pow_ if pow_ not in ['-', None] else None
            col += 2

        database[cell_type] = {
            '效率': efficiency_dict,
            '功率': power_dict,
        }

    wb.close()
    return database
def _fuzzy_match_cell_type(pv_cell_type: str, available_types: list) -> Optional[str]:
    """
    模糊匹配电池类型：先按技术关键词筛选，再按尺寸优先级排序。
    支持：'异质结电池'、'TOPCon组件'、'PERC单晶' 等各种表达方式。
    """
    # 技术关键词映射（输入中含该词 → 候选列表中含对应词）
    TECH_KEYWORDS = {
        '异质结': '异质结',
        'HJT': '异质结',
        'topcon': 'TOPCon',
        'TOPCon': 'TOPCon',
        'TOPCON': 'TOPCon',
        'perc': 'PERC',
        'PERC': 'PERC',
        'xbc': 'XBC',
        'XBC': 'XBC',
    }

    # 1. 精确子串匹配（原逻辑保留）
    candidates = [t for t in available_types if pv_cell_type in t or t in pv_cell_type]

    # 2. 技术关键词匹配兜底
    if not candidates:
        for kw, target in TECH_KEYWORDS.items():
            if kw in pv_cell_type:
                candidates = [t for t in available_types if target in t]
                break

    if not candidates:
        return None

    # 3. 按尺寸优先级排序：182×210 > 182 > 210 > 其他
    def priority(t: str) -> int:
        if '182×210' in t or '182*210' in t:
            return 0
        elif '182' in t:
            return 1
        elif '210' in t:
            return 2
        return 3

    candidates.sort(key=priority)
    return candidates[0]

@register_operator
def query_pv_module_parameters(
        pv_cell_type: str = 'TOPCon单晶组件 (182×210mm)',
        year: str = '2024'
) -> dict:
    """
    光伏组件参数查询函数

    功能描述：
    根据电池类型和年份，从Excel表格中查询光伏组件的详细技术参数，
    包括光伏组件的面积、转换效率和额定功率。
    数据基于2024-2030年光伏电池技术发展预测。

    参数说明：
    pv_cell_type: 电池类型（默认 'TOPCon单晶组件 (182×210mm)'）
                  可选值（精确匹配优先，模糊匹配按尺寸优先级兜底）：
                   - 'PERC p型单晶组件 (182mm 方片)'
                   - 'PERC p型单晶组件 (210mm 方片)'
                   - 'TOPCon单晶组件 (182mm 方片)'
                   - 'TOPCon单晶组件 (182×210mm)'
                   - 'TOPCon单晶组件 (210mm 方片)'
                   - '异质结组件（210mm 方片）'
                   - 'XBC组件 (182×210mm)'

    year: 年份（默认 '2024'）
          可选值：'2024', '2025', '2026', '2027', '2028', '2030'

    返回值说明：
        pv_module_conversion_efficiency: 单块光伏组件转换效率 (%)
        pv_module_rated_power: 单块光伏组件额定功率 (W)

    示例1：查询默认参数（TOPCon 182×210mm 2024年）
    result = query_pv_module_parameters()

    示例2：仅传入类型关键词，自动模糊匹配（优先182×210）
    result = query_pv_module_parameters('TOPCon单晶组件', '2026')

    示例3：查询XBC组件2030年参数
    result = query_pv_module_parameters('XBC组件 (182×210mm)', '2030')
    """
    print(f"📊 接收到查询参数:")
    print(f"   电池类型={pv_cell_type}")
    print(f"   年份={year}")

    year = str(year)

    # 确定Excel文件路径
    script_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'basic')
    excel_path  = os.path.join(script_dir, '光伏电池参数汇总表_2024-2030.xlsx')

    # 加载数据库
    try:
        pv_database = _load_pv_database(excel_path )
        # print(f"✓ 成功加载数据库，包含 {len(pv_database)} 种电池类型")
    except Exception as e:
        raise RuntimeError(f"❌ 加载Excel数据失败: {e}")

    available_types = list(pv_database.keys())

    # 精确匹配
    matched_type = pv_cell_type if pv_cell_type in pv_database else None

    # 模糊匹配兜底
    if matched_type is None:
        matched_type = _fuzzy_match_cell_type(pv_cell_type, available_types)

    if matched_type is None:
        raise ValueError(
            f"❌ 无法匹配电池类型: {pv_cell_type}\n"
            f"可选类型: {', '.join(available_types)}"
        )

    if matched_type != pv_cell_type:
        print(f"⚠️ 未精确匹配，自动使用: {matched_type}")

    # 年份验证
    valid_years = ['2024', '2025', '2026', '2027', '2028', '2030']
    if year not in valid_years:
        raise ValueError(
            f"❌ 不支持的年份: {year}\n"
            f"可选年份: {', '.join(valid_years)}"
        )

    # 获取组件参数
    module_data = pv_database[matched_type]
    efficiency = module_data['效率'][year]/100
    power = module_data['功率'][year]

    if efficiency is None or power is None:
        print(f"⚠️ 警告: {year}年的数据不可用")
    result = {
        'pv_module_conversion_efficiency': efficiency,
        'pv_module_rated_power': power,
    }

    return result


# 注册函数名称映射
register_name_mapping("query_pv_module_parameters", "query_pv_module_parameters")