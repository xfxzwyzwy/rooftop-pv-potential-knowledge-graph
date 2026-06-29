"""
可利用屋顶面积计算函数
基于屋顶总面积计算光伏系统可实际利用的面积
Generated at: 2025-01-10
"""

from src.utils.calculator_base import register_operator, register_name_mapping
from typing import Union, Optional


@register_operator
def calculate_usable_roof_area_based_on_utilization_factor(
        total_building_roof_area: float,
        utilization_factor: float = 0.35
) -> float:
    """
    可用屋顶面积计算函数

    功能描述：
    基于建筑屋顶总面积，计算光伏系统可实际利用的安装面积。
    该函数考虑屋顶遮挡、维护通道、安全距离等因素，
    评估屋顶实际可用于安装光伏组件的有效面积。

    参数说明：
    total_building_roof_area: 屋顶总面积，单位：平方米 (m²)
                       （指屋顶的整体面积，包括所有可用和不可用区域）

    utilization_factor: 可利用系数，范围：0-1（默认0.35）
                  表示屋顶实际可用于安装光伏组件的比例

    返回值说明：
    usable_roof_area：可用屋顶面积，单位：平方米 (m²)


    示例1：
    某居民平屋顶总面积150m²，利用率70%：
    可利用面积 = 150 × 0.70 = 105 m²

    示例2：
    某工业厂房屋顶1200m²，扣除设备和通道后利用率75%：
    可利用面积 = 1200 × 0.75 = 900 m²
    """
    print(f"📊 接收到参数:")
    print(f"   屋顶总面积={total_building_roof_area} m²")
    print(f"   可利用系数={utilization_factor}")

    # 参数有效性检查
    if total_building_roof_area <= 0:
        raise ValueError(f"❌ 屋顶总面积必须大于0，当前值: {total_building_roof_area} m²")
    if not 0 < utilization_factor <= 1:
        raise ValueError(f"❌ 可利用系数必须在0-1之间，当前值: {utilization_factor}")

    usable_roof_area = total_building_roof_area * utilization_factor

    # print(f"✓ 计算完成:")
    # print(f"   → 屋顶可用面积: {usable_roof_area:.2f} m²")

    return round(usable_roof_area, 2)


# 注册函数名称映射
register_name_mapping("calculate_usable_roof_area_based_on_utilization_factor", "calculate_usable_roof_area_based_on_utilization_factor")