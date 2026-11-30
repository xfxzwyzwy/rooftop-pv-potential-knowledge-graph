
"""
基于STC装机容量，采用PVWatts V8的NOCT温度模型进行逐时温度修正。

计算流程：
1. 使用逐小时倾斜面辐照度、环境温度和风速，按PVWatts V8采用的NOCT方法估算电池温度；
2. 使用组件功率温度系数修正STC额定功率对应的逐时输出；
3. 乘以PVWatts默认其他系统损失保留系数0.86；
4. 乘以逆变器效率0.96，得到交流侧逐时输出功率；
5. 累计全年逐时交流侧发电量。

NOCT温度模型：
    v_adj = max(0.001, 0.51 * v)
    T_cell = T_amb
        + (G_POA / 800)
        * (T_NOCT - 20)
        * (1 - eta_STC / tau_alpha)
        * 9.5 / (5.7 + 3.8 * v_adj)

逐时功率及年发电量：
    P_AC,t = P_STC * (G_POA,t / 1000)
             * [1 + gamma_pmp * (T_cell,t - 25)]
             * 0.86 * 0.96
    E_year = sum(P_AC,t * 1h)

适用设定：
- 本算子面向屋顶固定安装，采用PVWatts V8 Fixed Roof Mount对应的NOCT=49°C；
- tau_alpha=0.9；
- 风速高度修正系数采用0.51（低层安装假设）；
- 输入的装机容量为STC额定直流装机容量，不因温度修正而改变；
- 其他系统损失保留系数固定采用0.86，对应PVWatts默认14%系统损失；该默认损失包含遮挡等损失项，若上游已显式处理遮挡，应避免重复折减；
- 逆变器效率固定采用0.96；
- 0.86不包含逆变器效率，也不包含已单独计算的组件温度损失。

说明：
本算子采用PVWatts V8的NOCT温度计算方法及温度修正功率关系，
并采用其默认系统损失和逆变器效率作为城市尺度评估的经验参数。
本算子不模拟IAM、光谱、逆变器削峰、双面组件等其他PVWatts子模型，
因此不是完整复刻PVWatts V8。
参考：
- NREL/SAM Help, PVWatts Version 8：Fixed Roof Mount的T_NOCT=49°C；
- Gilman et al. (2018), SAM Photovoltaic Model Technical Reference Update,
  NREL/TP-6A20-67399, NOCT cell temperature model.
"""

import math
from typing import List

from src.utils.calculator_base import register_operator, register_name_mapping


def _validate_finite_number(value, name: str) -> float:
    """将输入转换为有限浮点数。"""
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} 必须是数值") from exc

    if not math.isfinite(result):
        raise ValueError(f"{name} 必须是有限数值")

    return result


def _validate_hourly_series(values, name: str) -> List[float]:
    """验证完整自然年的逐小时序列，并转换为float。"""
    if isinstance(values, (str, bytes, dict)):
        raise ValueError(f"{name} 必须是逐小时数值序列")

    try:
        series = list(values)
    except TypeError as exc:
        raise ValueError(f"{name} 必须是逐小时数值序列") from exc

    if len(series) not in (8760, 8784):
        raise ValueError(
            f"{name} 必须包含完整一年的8760或8784条逐小时记录，"
            f"当前为{len(series)}条"
        )

    result = []
    for hour, value in enumerate(series):
        result.append(_validate_finite_number(value, f"{name}[{hour}]"))

    return result


@register_operator
def calculate_annual_electricity_generation_based_on_installed_capacity_and_dynamic_power(
        installed_capacity: float,
        hourly_solar_irradiance_on_optimal_tilted_surface: List[float],
        hourly_ambient_temperature: List[float],
        hourly_wind_speed: List[float],
        pv_module_conversion_efficiency: float,
        pv_module_temperature_coefficient: float = -0.004,
        pv_module_noct_temperature: float = 49.0,
        pv_module_tau_alpha: float = 0.9,
        other_system_performance_ratio: float = 0.86,
        inverter_efficiency: float = 0.96,
) -> float:
    """
    功能描述：
        基于STC额定装机容量，采用PVWatts V8屋顶固定安装对应的NOCT温度模型，
        逐小时修正组件输出功率并累计年发电量。

    输入参数：
        installed_capacity:
            STC额定直流装机容量，kW。

        hourly_solar_irradiance_on_optimal_tilted_surface:
            最佳倾角组件平面的平均辐照度，W/m²；
            必须为8760或8784条记录。

        hourly_ambient_temperature:
            与辐照度时间轴一致的逐小时环境气温，°C。

        hourly_wind_speed:
            与辐照度时间轴一致的逐小时风速，m/s。
            风速需代表气象数据所对应的测量高度；本算子按低层屋顶安装假设
            乘以0.51进行风速高度修正。

        pv_module_conversion_efficiency:
            组件STC额定转换效率，小数形式，用于NOCT温度模型中的参考效率。

        pv_module_temperature_coefficient:
            组件最大功率温度系数gamma_pmp，单位1/°C，通常为负值。
            默认-0.004。

        pv_module_noct_temperature:
            标称工作电池温度NOCT，°C。
            屋顶固定安装采用PVWatts V8对应值49°C。

        pv_module_tau_alpha:
            组件盖板透射率与吸收率的乘积，无量纲。
            默认0.9。
        
        other_system_performance_ratio:
            PVWatts其他系统损失，默认0.86.
        inverter_efficiency:
            逆变器效率，默认0.96。
    返回值：
        annual_electricity_generation:
            年交流侧发电量，kWh。

    注意：
        1. 装机容量始终采用STC额定直流容量，不进行温度修正。
        2. 温度修正仅作用于逐时输出功率。
        3. 其他系统损失保留系数固定为0.86，逆变器效率固定为0.96；注意检查与上游遮挡处理是否重复。
        4. 输出为交流侧发电量；装机容量仍为STC额定直流装机容量。
        5. 本算子使用逐小时平均辐照度，时间步长固定为1小时。
    """

    capacity = _validate_finite_number(installed_capacity, "installed_capacity")
    

    eta_stc = _validate_finite_number(
        pv_module_conversion_efficiency,
        "pv_module_conversion_efficiency"
    )

    gamma_pmp = _validate_finite_number(
        pv_module_temperature_coefficient,
        "pv_module_temperature_coefficient"
    )

    noct = _validate_finite_number(
        pv_module_noct_temperature,
        "pv_module_noct_temperature"
    )

    tau_alpha = _validate_finite_number(
        pv_module_tau_alpha,
        "pv_module_tau_alpha"
    )

    if capacity <= 0:
        raise ValueError("installed_capacity 必须大于0")

    if not (0 < eta_stc <= 1):
        raise ValueError("pv_module_conversion_efficiency必须在(0, 1]范围内")

    if not (-0.02 <= gamma_pmp <= 0):
        raise ValueError(
            "pv_module_temperature_coefficient必须在[-0.02, 0]范围内，单位1/°C"
        )

    if noct <= 20:
        raise ValueError("pv_module_noct_temperature必须大于20°C")

    if not (0 < tau_alpha <= 1):
        raise ValueError("pv_module_tau_alpha必须在(0, 1]范围内")

    if eta_stc >= tau_alpha:
        raise ValueError(
            "pv_module_conversion_efficiency必须小于pv_module_tau_alpha，"
            "请检查组件效率和tau_alpha"
        )

    irradiances = _validate_hourly_series(
        hourly_solar_irradiance_on_optimal_tilted_surface,
        "hourly_solar_irradiance_on_optimal_tilted_surface"
    )

    ambient_temperatures = _validate_hourly_series(
        hourly_ambient_temperature,
        "hourly_ambient_temperature"
    )

    wind_speeds = _validate_hourly_series(
        hourly_wind_speed,
        "hourly_wind_speed"
    )

    if any(value < 0 for value in irradiances):
        raise ValueError("逐小时倾斜面辐照度不能为负数")

    if any(value < 0 for value in wind_speeds):
        raise ValueError("逐小时风速不能为负数")

    if not (
        len(irradiances)
        == len(ambient_temperatures)
        == len(wind_speeds)
    ):
        raise ValueError(
            "逐小时倾斜面辐照度、环境温度和风速序列长度必须一致"
        )

    # PVWatts V8固定屋顶安装的NOCT模型参数
    reference_irradiance = 1000.0
    noct_reference_irradiance = 800.0
    reference_cell_temperature = 25.0
    wind_height_factor = 0.51
    hourly_duration = 1.0

    annual_electricity_generation = 0.0

    for irradiance, ambient_temperature, wind_speed in zip(
            irradiances, ambient_temperatures, wind_speeds):

        if irradiance <= 0:
            continue

        # 风速高度修正
        adjusted_wind_speed = max(0.001, wind_height_factor * wind_speed)

        # PVWatts V8 NOCT电池温度模型
        cell_temperature = (
            ambient_temperature
            + (irradiance / noct_reference_irradiance)
            * (noct - 20.0)
            * (1.0 - eta_stc / tau_alpha)
            * (9.5 / (5.7 + 3.8 * adjusted_wind_speed))
        )

        # 温度对组件STC额定功率的修正
        temperature_factor = max(
            0.0,
            1.0 + gamma_pmp * (cell_temperature - reference_cell_temperature)
        )

        # 逐时交流侧输出功率（kW）
        # 0.86：其他系统损失保留系数
        # 0.96：逆变器转换效率
        hourly_power_kw = (
            capacity
            * (irradiance / reference_irradiance)
            * temperature_factor
            * other_system_performance_ratio
            * inverter_efficiency
        )

        annual_electricity_generation += hourly_power_kw * hourly_duration

    print(
        "📊 PVWatts V8 NOCT动态功率模型："
        f"装机容量={capacity}kW，"
        f"组件效率={eta_stc:.4f}，"
        f"NOCT={noct:.1f}°C，"
        f"其他系统损失保留系数={other_system_performance_ratio:.2f}，"
        f"逆变器效率={inverter_efficiency:.2f}，"
        f"年交流侧发电量={annual_electricity_generation:.2f}kWh"
    )

    return round(annual_electricity_generation, 2)


register_name_mapping(
    "calculate_annual_electricity_generation_based_on_installed_capacity_and_dynamic_power",
    "calculate_annual_electricity_generation_based_on_installed_capacity_and_dynamic_power"
)
