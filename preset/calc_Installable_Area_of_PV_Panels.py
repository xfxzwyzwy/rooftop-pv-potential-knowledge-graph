"""基于城市总体可用屋顶面积估算可安装光伏板面积。

本算子保留原有总体面积折算法；组件行间距由独立算子提供，
单块组件实体面积由已有 calculate_single_pv_module_area 算子提供。
"""
import math
from src.utils.calculator_base import register_operator, register_name_mapping


@register_operator
def calculate_installable_pv_panel_area(
        roof_area_suitable_for_pv_layout: float,
        pv_module_width: float,
        minimum_pv_module_interrow_distance: float,
        single_pv_module_area: float
) -> dict:
    """根据总体屋顶面积估算可安装组件数量及组件实体面积。

    Args:
        roof_area_suitable_for_pv_layout: 可用于组件排布的屋顶总面积（m²）。
        pv_module_width: 组件横向宽度（m）。
        minimum_pv_module_interrow_distance: 独立间距算子输出的行间距 D（m）。
        single_pv_module_area: 由已有单块组件面积算子计算的组件实体面积（m²）。

    Returns:
        installable_pv_panel_area: 可安装组件实体总面积（m²）。
        number_of_panels: 估算可安装组件数量（块）。
    """
    print("📊 [执行算子] calculate_installable_pv_panel_area（总体面积法）")
    values = {
        "roof_area_suitable_for_pv_layout": roof_area_suitable_for_pv_layout,
        "pv_module_width": pv_module_width,
        "minimum_pv_module_interrow_distance": minimum_pv_module_interrow_distance,
        "single_pv_module_area": single_pv_module_area,
    }
    if any(v is None or v <= 0 for v in values.values()):
        raise ValueError(f"面积、组件尺寸和行间距必须大于0：{values}")

    unit_footprint_area = pv_module_width * minimum_pv_module_interrow_distance
    number_of_panels = math.floor(roof_area_suitable_for_pv_layout / unit_footprint_area)
    installable_pv_panel_area = number_of_panels * single_pv_module_area
    print(f"   单块组件排布占地单元面积: {unit_footprint_area:.3f} m²")
    print(f"   估算组件数量: {number_of_panels} 块")
    print(f"✓ 可安装光伏板实体面积: {installable_pv_panel_area:.2f} m²")
    return {
        "installable_pv_panel_area": round(installable_pv_panel_area, 2),
        "number_of_panels": int(number_of_panels),
    }


register_name_mapping("calculate_installable_pv_panel_area", "calculate_installable_pv_panel_area")
