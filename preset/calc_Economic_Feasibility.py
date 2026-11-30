"""
基于全生命周期折现LCOE的光伏项目经济可行性评估算子。

计算边界：全投资、固定实际电价与固定实际运维费用；不包含税费、补贴、
贷款融资、通货膨胀以及电力自用/上网比例的区分。

输出：
1. levelized_cost_of_energy：平准化度电成本（元/kWh）
2. net_present_value：项目全生命周期净现值（元）
3. is_economically_feasible：经济可行性判断
4. net_present_value_payback_year：累计折现现金流首次转正的年份；未转正则为 None
5. internal_rate_of_return：内部收益率（小数形式，例如 0.105 表示 10.5%）；不存在有效解则为 None
6. static_payback_year：静态投资回收期（整数年份）；未回收则为 None

逐年现金流、累计NPV和累计未折现现金流仅在算子内部计算，不作为最终输出参数。
"""

import math
from typing import Any, Dict, Optional

from src.utils.calculator_base import register_operator, register_name_mapping


@register_operator
def calc_economic_feasibility_based_on_lcoe(
    annual_electricity_generation: float,
    installed_capacity: float,
    electricity_price: float,
    initial_cost_per_watt: float = 3.5,
    annual_om_per_watt: float = 0.05,
    project_lifetime: int = 25,
    discount_rate: float = 0.08,
    degradation_rate: float = 0.006,
    salvage_ratio: float = 0,
    replacement_costs: Dict[int, float] = {},
) -> Dict[str, Any]:
    """计算LCOE、NPV、经济可行性、NPV转正年份、IRR和静态投资回收期。

    必需参数
    --------
    annual_electricity_generation : float
        第1个运行年的发电量，kWh（不是多年平均发电量）。
    installed_capacity : float
        光伏系统装机容量，kW。
    electricity_price : float
        有效电价，元/kWh；在整个评估期内保持不变。

    可选参数
    --------
    initial_cost_per_watt : float
        单位装机初始全投资，元/W，默认3.5。
    annual_om_per_watt : float
        单位装机每年运行维护成本，元/(W·年)，默认0.05。
    project_lifetime : int
        项目运行年限，默认25年。
    discount_rate : float
        年折现率，小数形式（0.05代表5%），默认0.08。
    degradation_rate : float
        年发电量衰减率，小数形式，默认0.006。
    salvage_ratio : float
        期末残值与初始投资之比，默认0.00。
    replacement_costs : dict[int, float]
        指定年份的额外设备更换成本，例：{12: 20000.0}（元）；
        第1年对应运行年1，在该年末发生并折现。默认{}（无更换成本）。

    说明
    ----
    NPV采用与LCOE相同的现金流边界：
        NPV = 电价 × 折现发电量 - 折现总成本

    NPV转正年份根据逐年累计折现净现金流确定。
    IRR根据初始投资及各年未折现净现金流求解。
    本算子不考虑税费，因此不单独计提折旧；折旧是会计/税务处理，
    不是项目现金流中的直接现金支出。
    """

    def as_finite_number(value: Any, name: str) -> float:
        if isinstance(value, bool):
            raise ValueError(f"{name} 必须是数值，不能是布尔值。")
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name} 必须是有效数值。") from exc
        if not math.isfinite(number):
            raise ValueError(f"{name} 必须是有限数值。")
        return number

    e1 = as_finite_number(
        annual_electricity_generation, "annual_electricity_generation"
    )
    capacity_kw = as_finite_number(installed_capacity, "installed_capacity")
    price = as_finite_number(electricity_price, "electricity_price")
    capex_unit = as_finite_number(initial_cost_per_watt, "initial_cost_per_watt")
    om_unit = as_finite_number(annual_om_per_watt, "annual_om_per_watt")
    r = as_finite_number(discount_rate, "discount_rate")
    d = as_finite_number(degradation_rate, "degradation_rate")
    salvage_fraction = as_finite_number(salvage_ratio, "salvage_ratio")

    if e1 <= 0:
        raise ValueError("annual_electricity_generation 必须大于0 kWh。")
    if capacity_kw <= 0:
        raise ValueError("installed_capacity 必须大于0 kW。")
    if price < 0:
        raise ValueError("electricity_price 不能为负。")
    if capex_unit <= 0 or om_unit < 0:
        raise ValueError("单位投资必须大于0，年度运维成本不能为负。")
    if r < 0:
        raise ValueError("discount_rate 不能为负。")
    if not (0 <= d < 1):
        raise ValueError("degradation_rate 必须介于0（含）和1（不含）之间。")
    if not (0 <= salvage_fraction <= 1):
        raise ValueError("salvage_ratio 必须介于0和1之间。")

    if isinstance(project_lifetime, bool):
        raise ValueError("project_lifetime 必须是正整数。")
    try:
        lifetime_float = float(project_lifetime)
    except (TypeError, ValueError) as exc:
        raise ValueError("project_lifetime 必须是正整数。") from exc
    if (
        not math.isfinite(lifetime_float)
        or not lifetime_float.is_integer()
        or lifetime_float < 1
    ):
        raise ValueError("project_lifetime 必须是正整数。")
    lifetime = int(lifetime_float)

    # 设备更换费用按运行年份指定；None或空字典表示不考虑更换。
    replacements: Dict[int, float] = {}
    if replacement_costs is not None:
        if not isinstance(replacement_costs, dict):
            raise ValueError("replacement_costs 必须是 {运行年份: 更换成本(元)} 字典。")
        for raw_year, raw_cost in replacement_costs.items():
            if isinstance(raw_year, bool):
                raise ValueError("设备更换年份必须是正整数。")
            try:
                year_number = float(raw_year)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"无效的设备更换年份：{raw_year!r}") from exc
            if not math.isfinite(year_number) or not year_number.is_integer():
                raise ValueError(f"设备更换年份必须是整数：{raw_year!r}")
            year = int(year_number)
            if not (1 <= year <= lifetime):
                raise ValueError(f"设备更换年份必须在1至{lifetime}年内：{year}")
            cost = as_finite_number(raw_cost, f"replacement_costs[{year}]")
            if cost < 0:
                raise ValueError("设备更换费用不能为负。")
            if year in replacements:
                raise ValueError(f"设备更换年份重复：{year}")
            replacements[year] = cost

    capacity_w = capacity_kw * 1000.0
    initial_investment = capacity_w * capex_unit
    annual_om = capacity_w * om_unit
    salvage_value = initial_investment * salvage_fraction

    # 内部过程结果：第0年为初始投资，第1年至项目结束为年度现金流。
    # 年度收入按固定有效电价计算；发电量按年衰减率递减。
    annual_cash_flows = [-initial_investment]
    discounted_cash_flows = [-initial_investment]

    present_value_generation = 0.0
    present_value_om = 0.0
    present_value_replacements = 0.0

    for year in range(1, lifetime + 1):
        annual_generation = e1 * (1.0 - d) ** (year - 1)
        annual_revenue = price * annual_generation
        annual_replacement = replacements.get(year, 0.0)

        # 残值作为项目最后一年末的现金流入。
        annual_salvage = salvage_value if year == lifetime else 0.0
        annual_net_cash_flow = (
            annual_revenue - annual_om - annual_replacement + annual_salvage
        )
        annual_cash_flows.append(annual_net_cash_flow)

        discount_factor = (1.0 + r) ** year
        discounted_cash_flows.append(annual_net_cash_flow / discount_factor)

        present_value_generation += annual_generation / discount_factor
        present_value_om += annual_om / discount_factor
        present_value_replacements += annual_replacement / discount_factor

    present_value_salvage = salvage_value / (1.0 + r) ** lifetime
    present_value_cost = (
        initial_investment
        + present_value_om
        + present_value_replacements
        - present_value_salvage
    )

    if (
        not math.isfinite(present_value_cost)
        or not math.isfinite(present_value_generation)
    ):
        raise ValueError("折现结果超出数值范围，请检查输入参数。")
    if present_value_generation <= 0:
        raise ValueError("全生命周期折现发电量必须大于0。")
    if present_value_cost < 0:
        raise ValueError("成本现值为负，请检查残值和其他成本设置。")

    levelized_cost_of_energy = present_value_cost / present_value_generation
    revenue_present_value = price * present_value_generation
    net_present_value = revenue_present_value - present_value_cost

    is_break_even = math.isclose(
        price, levelized_cost_of_energy, rel_tol=1e-10, abs_tol=1e-12
    )
    is_economically_feasible = net_present_value >= 0 or is_break_even

    # 逐年累计折现现金流：首次严格大于0的年份即NPV转正年份。
    cumulative_npv = -initial_investment
    net_present_value_payback_year = None
    for year in range(1, lifetime + 1):
        cumulative_npv += discounted_cash_flows[year]
        if cumulative_npv > 0:
            net_present_value_payback_year = year
            break

    # 静态投资回收期：累计未折现净现金流首次达到或超过0的年份。
    cumulative_cash_flow = -initial_investment
    static_payback_year = None
    for year in range(1, lifetime + 1):
        cumulative_cash_flow += annual_cash_flows[year]
        if cumulative_cash_flow >= 0:
            static_payback_year = year
            break

    # IRR：求使未折现年度现金流现值之和为0的折现率。
    # 对常规“初始投资为负、后续净现金流为正”的现金流，
    # 采用二分法求解；若无法建立有效根区间，则返回None。
    def npv_at_rate(rate: float) -> float:
        if rate <= -1.0:
            return math.inf
        return sum(
            cash_flow / ((1.0 + rate) ** year)
            for year, cash_flow in enumerate(annual_cash_flows)
        )

    def calculate_irr() -> Optional[float]:
        npv_zero = npv_at_rate(0.0)
        if not math.isfinite(npv_zero):
            return None
        if math.isclose(npv_zero, 0.0, rel_tol=1e-12, abs_tol=1e-8):
            return 0.0

        if npv_zero > 0:
            low, high = 0.0, 1.0
            high_value = npv_at_rate(high)
            while high_value > 0 and high < 1_000_000:
                high *= 2.0
                high_value = npv_at_rate(high)
            if not math.isfinite(high_value) or high_value > 0:
                return None
        else:
            low, high = -0.999999, 0.0
            low_value = npv_at_rate(low)
            if not math.isfinite(low_value) or low_value < 0:
                return None

        low_value = npv_at_rate(low)
        high_value = npv_at_rate(high)
        if low_value * high_value > 0:
            return None

        for _ in range(200):
            mid = (low + high) / 2.0
            mid_value = npv_at_rate(mid)
            if not math.isfinite(mid_value):
                return None
            if abs(mid_value) < 1e-7 or (high - low) < 1e-12:
                return mid
            if (low_value > 0 and mid_value > 0) or (
                low_value < 0 and mid_value < 0
            ):
                low, low_value = mid, mid_value
            else:
                high, high_value = mid, mid_value
        return (low + high) / 2.0

    internal_rate_of_return = calculate_irr()

    return {
        "levelized_cost_of_energy": round(levelized_cost_of_energy, 6),  # 平准化度电成本（元/kWh）
        "is_economically_feasible": is_economically_feasible,  # 经济可行性
        "net_present_value": round(net_present_value, 2),  # 项目净现值（元）
        "net_present_value_payback_year": net_present_value_payback_year,  # NPV转正年份；未转正为None
        "internal_rate_of_return": round(internal_rate_of_return, 8) if internal_rate_of_return is not None else None,  # 内部收益率，小数形式
        "static_payback_year": static_payback_year,  # 静态投资回收期；未回收为None
    }


register_name_mapping(
    "calc_economic_feasibility_based_on_lcoe",
    "calc_economic_feasibility_based_on_lcoe",
)
