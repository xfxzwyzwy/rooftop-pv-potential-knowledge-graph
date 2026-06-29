"""
最佳倾角计算函数
基于论文：Energy 94 (2016) 233e242 "Photovoltaic potential and land-use estimation methodology"
Generated at: 2025-01-04
"""

from src.utils.calculator_base import register_operator, register_name_mapping
from typing import Union, Optional


@register_operator
def calculate_optimal_tilt_angle_based_on_empirical_formula(latitude: float) -> float:
    """
    固定式光伏最佳倾角计算函数

    功能描述：
    根据当地纬度计算固定式光伏阵列的最佳倾角。

    参数说明：
    latitude: 当地纬度，单位：度（北纬为正）

    返回值说明：
    optimal_pv_array_tilt_angle:最佳倾角，单位：度（范围：0° - 90°）
    
    计算公式：
    β_opt = -0.0049 × φ² + 1.0888 × φ
    其中 φ 为纬度（度）
    """
    print(f"📊 接收到参数: 纬度={latitude}°")
    
    # 公式20: β_opt = -0.0049·φ² + 1.0888·φ
    optimal_pv_array_tilt_angle = -0.0049 * latitude**2 + 1.0888 * latitude
    
    # 限制在合理范围内 [0°, 90°]
    optimal_pv_array_tilt_angle = max(0.0, min(90.0, optimal_pv_array_tilt_angle))
    
    # print(f"✓ 计算成功: 纬度 {latitude}° 对应的最佳倾角为 {optimal_pv_array_tilt_angle:.2f}°")
    
    return round(optimal_pv_array_tilt_angle, 2)


# 注册函数名称映射
register_name_mapping("calculate_optimal_tilt_angle_based_on_empirical_formula", "calculate_optimal_tilt_angle_based_on_empirical_formula")
