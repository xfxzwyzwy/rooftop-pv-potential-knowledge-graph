"""计算光伏组件最小行间距的独立算子。

计算公式沿用原 calc_Installable_Area_of_PV_Panels.py 中的国标经验公式，
不在本文件中设置组件尺寸、安装倾角或地理纬度等组件/区域参数。
"""
import math
from src.utils.calculator_base import register_operator, register_name_mapping


@register_operator
def calculate_minimum_pv_module_interrow_distance(
        pv_module_length: float,
        optimal_pv_array_tilt_angle: float,
        latitude: float
) -> float:
    """计算组件前后排最小防遮挡间距（m）。

    公式沿用原面积算子：D = L*cos(theta) + L*sin(theta)*shadow_factor。
    返回值：
        minimum_pv_module_interrow_distance：组件前后排最小防遮挡间距
    """
    if pv_module_length <= 0:
        raise ValueError("组件长度必须大于0。")
    if not 0 <= optimal_pv_array_tilt_angle < 90:
        raise ValueError("组件安装倾角应在 [0, 90) 度之间。")
    if not -90 <= latitude <= 90:
        raise ValueError("纬度应在 [-90, 90] 度之间。")

    theta = math.radians(optimal_pv_array_tilt_angle)
    lat = math.radians(latitude)
    tan_lat = math.tan(lat)
    numerator = 0.707 * tan_lat + 0.4338
    denominator = 0.707 - 0.4338 * tan_lat
    if denominator <= 0:
        raise ValueError(
            f"当前纬度({latitude}°)下太阳高度角过低，原经验公式无法计算有效间距。"
        )
    shadow_factor = numerator / denominator
    distance = pv_module_length * math.cos(theta) + pv_module_length * math.sin(theta) * shadow_factor
    minimum_pv_module_interrow_distance = max(0.0, distance)
    print(f"✓ 最小组件行间距 D = {minimum_pv_module_interrow_distance:.3f} m")
    return round(minimum_pv_module_interrow_distance, 6)


register_name_mapping(
    "calculate_minimum_pv_module_interrow_distance",
    "calculate_minimum_pv_module_interrow_distance"
)
