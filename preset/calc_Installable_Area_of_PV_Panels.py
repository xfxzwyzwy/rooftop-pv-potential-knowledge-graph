"""
计算可安装光伏板面积算子
基于论文：Renewable Energy 237 (2024) 121810 "A novel method for assessment rooftop PV potential based on remote sensing images"
及国家标准《光伏发电站设计规范》(GB 50797-2012)
Generated at: 2026-03-18
"""
from src.utils.calculator_base import register_operator, register_name_mapping
import math


# ── 私有辅助函数（可选）───────────────────────────────────
def _calculate_minimum_interrow_distance(l_pv: float, optimal_pv_array_tilt_angle: float, latitude: float) -> float:
    """
    内部工具函数：根据国标公式计算前后排光伏组件的安全间距 D
    公式保证冬至日上午9:00至下午15:00无阴影遮挡

    参数：
    l_pv: 单块光伏板长度 (m)
    optimal_pv_array_tilt_angle: 光伏板安装倾角 (度)
    latitude: 当地纬度 (度)

    返回：
    最小行间距 D (m)
    """
    theta_rad = math.radians(optimal_pv_array_tilt_angle)
    lat_rad = math.radians(latitude)

    tan_a = math.tan(lat_rad)

    numerator = 0.707 * tan_a + 0.4338
    denominator = 0.707 - 0.4338 * tan_a

    # 避免分母为0或负数（发生在高纬度地区，冬至日极夜或太阳高度角极低情况）
    if denominator <= 0:
        raise ValueError(f"⚠️ 当前纬度({latitude}°)下太阳高度角过低，无法使用此经验公式计算有效间距。")

    shadow_factor = numerator / denominator

    # 计算间距 D = L_PV * cos(θ) + L_PV * sin(θ) * shadow_factor
    d = l_pv * math.cos(theta_rad) + l_pv * math.sin(theta_rad) * shadow_factor

    return max(0.0, d)


# ── 核心算子函数 ────────────────────────────────────────
@register_operator
def calculate_installable_pv_panel_area(
        usable_roof_area: float,
        latitude: float,
        pv_module_length: float,
        pv_module_width: float,
        optimal_pv_array_tilt_angle: float
) -> dict:
    """
    功能描述：
    基于可用屋顶面积、当地纬度以及光伏板的物理尺寸和安装倾角，计算实际可安装的光伏板总面积。
    该计算结合了国标中防止冬至日早9点阴影遮挡的几何排布间距公式。

    参数说明：
    usable_roof_area: 可用屋顶总面积，单位：平方米 (m²)（必需参数）
    latitude: 当地纬度，单位：度 (°)（必需参数）
    pv_panel_length: 单块光伏板长度，单位：米 (m)（必需参数 / 代表倾斜面贴合边）
    pv_panel_width: 单块光伏板宽度，单位：米 (m)（必需参数 / 代表横向铺设边）
    optimal_pv_array_tilt_angle: 光伏板最佳安装倾角，单位：度 (°)（必需参数）

    返回值说明：
    installable_pv_panel_area: 实际可安装的光伏板总面积，单位：平方米 (m²)
    number_of_panels: 可安装的光伏板总块数，单位：块
    """
    # 1. 入参日志
    print(f"📊 [执行算子] calculate_installable_pv_panel_area")
    print(f"   可用屋顶面积: {usable_roof_area} m²")
    print(f"   纬度: {latitude}°")
    print(f"   光伏板长宽: {pv_module_length}m × {pv_module_width}m")
    print(f"   安装倾角: {optimal_pv_array_tilt_angle}°")

    # 2. 入参校验
    if usable_roof_area <= 0 or pv_module_length <= 0 or pv_module_width <= 0:
        raise ValueError("❌ 面积或光伏板尺寸参数必须大于0")
    if optimal_pv_array_tilt_angle < 0 or optimal_pv_array_tilt_angle >= 90:
        raise ValueError("❌ 倾角参数应在 [0, 90) 度之间")
    if latitude < -90 or latitude > 90:
        raise ValueError("❌ 纬度参数应在 [-90, 90] 度之间")

    # 3. 核心逻辑
    # 第一步：计算防遮挡安全间距 D
    d = _calculate_minimum_interrow_distance(pv_module_length, optimal_pv_array_tilt_angle, latitude)

    # 第二步：计算单块光伏板及其所需防遮挡阴影的总占地单元面积
    unit_footprint_area = d * pv_module_width

    # 避免除以0或无效占地
    if unit_footprint_area <= 0:
        return {'installable_pv_panel_area': 0.0, 'number_of_panels': 0}

    # 第三步：计算可安装的光伏板数量（考虑到现实中只能安装整数块，采用向下取整）
    number_of_panels = math.floor(usable_roof_area / unit_footprint_area)
    print(f"   → 计算得出单排间距 D: {d:.2f} m")
    print(f"   → 计算得出可装光伏板数量: {number_of_panels} 块")

    # 第四步：计算可安装光伏板的总实体面积
    installable_pv_panel_area = number_of_panels * (pv_module_length * pv_module_width)

    # 4. 返回
    print(f"✓ 计算成功: 可安装光伏板面积为 {installable_pv_panel_area:.2f} m²,共 {number_of_panels} 块")
    return {
        'installable_pv_panel_area': round(installable_pv_panel_area, 2),
        'number_of_panels': number_of_panels
    }


# ── 注册名称映射 ─────────────────────────────────────────
register_name_mapping("calculate_installable_pv_panel_area", "calculate_installable_pv_panel_area")