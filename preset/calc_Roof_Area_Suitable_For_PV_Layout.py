"""屋顶光伏排布前的适宜面积计算算子。

本算子仅计算排除非排布因素后的适宜屋顶面积；
光伏组件倾角、行间距及排布造成的面积折减，由后续
calculate_installable_pv_panel_area 算子单独计算。

注意：rooftop_suitability_factor_excluding_array_spacing 默认值为0.5，
用户或情景分析可显式提供其他值；不可直接使用已包含排布损失的综合屋顶利用系数。
"""

import math

from src.utils.calculator_base import register_operator, register_name_mapping


@register_operator
def calculate_roof_area_suitable_for_pv_layout(
    total_building_roof_area: float,
    rooftop_suitability_factor_excluding_array_spacing: float= 0.5,
) -> float:
    """计算用于光伏组件排布的适宜屋顶面积。

    计算公式：
        roof_area_suitable_for_pv_layout = (
            total_building_roof_area
            * rooftop_suitability_factor_excluding_array_spacing
        )

    参数说明：
        total_building_roof_area: 建筑屋顶总面积，单位 m²。
        rooftop_suitability_factor_excluding_array_spacing:
            不包含光伏组件阵列间距折减的屋顶适宜性系数，范围 [0, 1]，默认值为0.5；
            用于排除屋顶障碍物、不可安装区域等非排布因素。
            用户、数据或情景分析可显式提供其他值，覆盖默认值。

    返回值说明：
        roof_area_suitable_for_pv_layout: 组件排布前的适宜屋顶面积，单位 m²。
            此值不是最终的 installable_pv_panel_area，后者需通过
            calculate_installable_pv_panel_area 进一步计算。
    """
    try:
        roof_area = float(total_building_roof_area)
        factor = float(rooftop_suitability_factor_excluding_array_spacing)
    except (TypeError, ValueError) as exc:
        raise ValueError("建筑屋顶总面积和屋顶适宜性系数必须为数值") from exc

    if not math.isfinite(roof_area) or roof_area < 0:
        raise ValueError("total_building_roof_area 必须为非负有限数")
    if not math.isfinite(factor) or not (0.0 <= factor <= 1.0):
        raise ValueError(
            "rooftop_suitability_factor_excluding_array_spacing 必须在 [0, 1] 范围内"
        )

    roof_area_suitable_for_pv_layout = roof_area * factor
    return round(roof_area_suitable_for_pv_layout, 2)


register_name_mapping(
    "calculate_roof_area_suitable_for_pv_layout",
    "calculate_roof_area_suitable_for_pv_layout",
)
