"""
最佳倾角计算器
基于CSWD数据和辐射模型，通过循环搜索找到最佳光伏安装倾角
包含Hay模型和Liu-Jordan模型两个算子
Generated at: 2025-01-10
"""
import sys
import os
# 将当前文件所在目录添加到Python搜索路径
current_dir = os.path.dirname(os.path.abspath(__file__))
if current_dir not in sys.path:
    sys.path.insert(0, current_dir)
from src.utils.calculator_base import register_operator, register_name_mapping
from typing import Dict

# 导入辐射模型库
from Basic_Hay_LiuJordan import (
    calculate_day_of_year,
    calculate_hour_angle,
    calculate_solar_declination_angle,
    calculate_solar_zenith_angle,
    calculate_solar_incidence_angle,
    calculate_direct_radiation_ratio,
    calculate_extraterrestrial_irradiance,
    calculate_sky_clearness_factor,
    calculate_inclined_irradiance_liu_jordan,
    calculate_inclined_irradiance_hay
)

# 导入CSWD数据解析器
from Basic_CSWD_Reader import load_epw_data


def _calculate_solar_irradiance_on_tilted_surface(
    hourly_data,
    latitude: float,
    longitude: float,
    tilt: float,
    azimuth: float,
    albedo: float,
    model_type: str = "hay",
    return_hourly: bool = False
):
    """
    内部函数：计算指定倾角下的年太阳辐射量
    
    参数：
        hourly_data: CSWD逐小时数据（DataFrame）
        latitude: 纬度（度）
        longitude: 经度（度）
        tilt: 倾角（度）
        azimuth: 方位角（度，正南为0）
        albedo: 地面反射率
        model_type: 模型类型，"hay"或"liu_jordan"
    
    返回：
        return_hourly=False（默认）：年总辐射量，kWh/m²，与原逻辑相同。
        return_hourly=True：元组（年总辐射量kWh/m²，逐小时平均辐照度列表W/m²）。
        所有CSWD小时均在列表中占据一个位置；原逻辑跳过的时段填0。
    """
    annual_total = 0.0
    hourly_irradiance = [] if return_hourly else None
    
    for idx, row in hourly_data.iterrows():
        dt = row['datetime']
        hour = dt.hour
        
        # 获取辐射数据
        I_H = float(row['GHI'])  # 水平面总辐射
        I_d = float(row['DHI'])  # 水平面散射辐射
        
        # 夜间或无辐射跳过；逐小时输出保留对应的0值，保证时间对齐
        if I_H < 0.001:
            if return_hourly:
                hourly_irradiance.append(0.0)
            continue
        
        # 计算积日
        n = calculate_day_of_year(dt.month, dt.day)
        
        # 计算时角
        omega = calculate_hour_angle(hour, longitude)
        
        # 计算太阳赤纬角
        delta = calculate_solar_declination_angle(n)
        
        # 计算太阳天顶角
        theta_s = calculate_solar_zenith_angle(latitude, delta, omega)
        
        # 太阳在地平线以下跳过（保持原算法），逐小时序列填0
        if theta_s >= 90:
            if return_hourly:
                hourly_irradiance.append(0.0)
            continue
        
        # 计算太阳入射角
        theta = calculate_solar_incidence_angle(latitude, delta, tilt, azimuth, omega)
        
        # 太阳在斜面后方跳过（保持原算法），逐小时序列填0
        if theta >= 90:
            if return_hourly:
                hourly_irradiance.append(0.0)
            continue
        
        # 计算直接辐射比
        R_b = calculate_direct_radiation_ratio(theta, theta_s)
        
        # 根据模型类型计算斜面辐射
        if model_type.lower() == "hay":
            # 计算大气层上界辐射
            I_o = calculate_extraterrestrial_irradiance(n, theta_s)
            # 计算天空晴朗因子
            f_Hw = calculate_sky_clearness_factor(I_H, I_d, I_o)
            # 使用Hay模型
            I_beta = calculate_inclined_irradiance_hay(I_H, I_d, R_b, tilt, albedo, f_Hw)
        else:
            # 使用Liu-Jordan模型
            I_beta = calculate_inclined_irradiance_liu_jordan(I_H, I_d, R_b, tilt, albedo)
        
        # 原有年辐射量累加逻辑保持不变
        annual_total += I_beta

        # 仅在最终最佳倾角确定后请求逐小时输出。
        # Hay/Liu-Jordan提供的是1小时的辐射量kWh/m²；
        # 换算为该小时平均辐照度W/m²：I_beta × 1000（时间步长1h）。
        if return_hourly:
            hourly_irradiance.append(I_beta * 1000.0)

    if return_hourly:
        return annual_total, hourly_irradiance
    return annual_total


@register_operator
def calculate_optimal_tilt_angle_and_annual_solar_irradiance_using_cswd_hay_model(
    region: str,
    pv_array_azimuth_angle: float = 0.0,
    ground_reflectance: float = 0.2,
    search_step_size: float = 1.0
) -> Dict:
    """
    Hay模型最佳倾角查询函数
    
    功能描述：
    基于CSWD逐小时气象数据，使用Hay各向异性散射模型，通过遍历倾角找到
    使年太阳辐射量最大的最佳倾角，并返回该最佳倾角及其对应的最大年辐射量。
    该模型考虑天空晴朗度，将散射辐射分为环天顶散射和各向同性散射，
    计算精度高于Liu-Jordan模型，适合精细化光伏系统设计。
    
    参数说明：
    region: 区域名称，如"江苏省"、"北京市"（必需参数）
    pv_array_azimuth_angle: 光伏阵列方位角，单位：度（正南为0°，东为负，西为正，默认0°）
    ground_reflectance: 地面平均反射率，无量纲（默认0.2，草地/混凝土约0.2，雪地约0.6）
    search_step_size: 倾角搜索步长，单位：度（默认1.0°，步长越小越精确但计算越慢）
    
    返回值说明：
    返回字典，包含：
        optimal_pv_array_tilt_angle: 最佳倾角（度）,
        annual_solar_irradiance_on_optimal_tilted_surface: 最佳倾角下的年太阳辐射量（kWh/m²）
        hourly_solar_irradiance_on_optimal_tilted_surface: 该倾角下逐小时平均辐照度（W/m²，8760/8784条）
        hourly_ambient_temperature: 同步逐小时环境气温（°C）
        hourly_wind_speed: 同步逐小时风速（m/s）
    
    计算原理：
    1. 遍历指定范围内的所有倾角（按步长）
    2. 对每个倾角，使用Hay模型计算年太阳辐射量
    3. 找到辐射量最大的倾角 → 即为最佳倾角
    4. 返回最佳倾角及其对应的最大辐射量
    
    Hay模型公式（公式C.2）：
    I_β = I_b × R_b + I_H × ρ × (1 - cosβ)/2 + I_d × [f_Hw × R_b + (1 + cosβ)/2 × (1 - f_Hw)]
    
    模型优势：
    - 考虑天空晴朗度，散射辐射计算更精确
    - 晴朗时，散射更集中在太阳周围（环天顶散射）
    - 阴天时，散射更均匀分布（各向同性散射）
    - 适用于高精度光伏系统设计和评估
    """
    print(f"📊 接收到参数:")
    print(f"   区域={region}")
    print(f"   方位角={pv_array_azimuth_angle}°")
    print(f"   地面反射率={ground_reflectance}")
    print(f"   搜索步长={search_step_size}°")
    
    # 1. 加载CSWD数据
    hourly_data, location_info = load_epw_data(region)
    
    if hourly_data is None or location_info is None:
        raise FileNotFoundError(f"❌ 未找到区域 '{region}' 的CSWD数据，请检查CSWD文件夹路径")
    
    latitude = location_info['latitude']
    longitude = location_info['longitude']
    
    # 2. 遍历倾角搜索最佳值
    tilt_start, tilt_end = 0, 90
    n_steps = int((tilt_end - tilt_start) / search_step_size) + 1
    
    annual_solar_irradiance_on_optimal_tilted_surface = -1.0
    optimal_pv_array_tilt_angle = 0.0
    
    print(f"🔍 开始搜索最佳倾角（基于Hay模型）...")
    print(f"   搜索范围: {tilt_start}°~{tilt_end}°，步长: {search_step_size}°")
    
    for i in range(n_steps):
        tilt = tilt_start + i * search_step_size
        
        # 计算当前倾角下的年太阳辐射量
        annual_irradiance = _calculate_solar_irradiance_on_tilted_surface(
            hourly_data, latitude, longitude, tilt, pv_array_azimuth_angle, ground_reflectance, "hay"
        )
        
        # 更新最大值
        if annual_irradiance > annual_solar_irradiance_on_optimal_tilted_surface:
            annual_solar_irradiance_on_optimal_tilted_surface = annual_irradiance
            optimal_pv_array_tilt_angle = tilt
        
        # 进度显示（每5度显示一次）
        # if i % 5 == 0 or tilt == tilt_end:
        #     print(f"   倾角 {tilt:.1f}°: {annual_irradiance:.1f} kWh/m²")

    # print(f"   最佳倾角: {optimal_pv_array_tilt_angle:.1f}°")
    # print(f"   最大年辐射量: {annual_solar_irradiance_on_optimal_tilted_surface:.1f} kWh/m²")
    
    # 最佳倾角确定后，只额外计算一次该倾角的完整逐小时辐照度序列。
    # 不改变上面的倾角搜索、年总量及原有两个输出字段。
    _, hourly_solar_irradiance_on_optimal_tilted_surface = (
        _calculate_solar_irradiance_on_tilted_surface(
            hourly_data, latitude, longitude, optimal_pv_array_tilt_angle,
            pv_array_azimuth_angle, ground_reflectance, "hay", return_hourly=True
        )
    )

    # P2/P3需要完整且同步的逐小时气象输入。
    if len(hourly_data) not in (8760, 8784):
        raise ValueError(f"CSWD逐小时记录数应为8760或8784，实际为{len(hourly_data)}")
    if len(hourly_solar_irradiance_on_optimal_tilted_surface) != len(hourly_data):
        raise ValueError("逐小时倾斜面辐照度与CSWD时间记录数不一致")

    return {
        'optimal_pv_array_tilt_angle': round(optimal_pv_array_tilt_angle, 1),
        'annual_solar_irradiance_on_optimal_tilted_surface': round(annual_solar_irradiance_on_optimal_tilted_surface, 1),
        'hourly_solar_irradiance_on_optimal_tilted_surface': hourly_solar_irradiance_on_optimal_tilted_surface,
        'hourly_ambient_temperature': hourly_data['hourly_ambient_temperature'].astype(float).tolist(),
        'hourly_wind_speed': hourly_data['hourly_wind_speed'].astype(float).tolist()
    }


# @register_operator
def calculate_optimal_tilt_angle_and_annual_solar_irradiance_using_liujordan_model(
    region: str,
    pv_array_azimuth_angle: float = 0.0,
    ground_reflectance: float = 0.2,
    search_step_size: float = 1.0
) -> Dict:
    """
    Liu-Jordan模型最佳倾角查询函数
    
    功能描述：
    基于CSWD逐小时气象数据，使用Liu-Jordan各向同性散射模型，通过遍历倾角找到
    使年太阳辐射量最大的最佳倾角，并返回该最佳倾角及其对应的最大年辐射量。
    该模型假设天空散射辐射均匀分布，适合快速估算光伏系统的最佳安装角度。
    
    参数说明：
    region: 区域名称，如"江苏省"、"北京市"（必需参数）
    pv_array_azimuth_angle: 光伏阵列方位角，单位：度（正南为0°，东为负，西为正，默认0°）
    ground_reflectance: 地面平均反射率，无量纲（默认0.2，草地/混凝土约0.2，雪地约0.6）
    search_step_size: 倾角搜索步长，单位：度（默认1.0°，步长越小越精确但计算越慢）
    
    返回值说明：
    返回字典，包含：
        optimal_pv_array_tilt_angle: 最佳倾角（度）,
        annual_solar_irradiance_on_optimal_tilted_surface: 最佳倾角下的年太阳辐射量（kWh/m²）
        hourly_solar_irradiance_on_optimal_tilted_surface: 该倾角下逐小时平均辐照度（W/m²，8760/8784条）
        hourly_ambient_temperature: 同步逐小时环境气温（°C）
        hourly_wind_speed: 同步逐小时风速（m/s）
    
    计算原理：
    1. 遍历指定范围内的所有倾角（按步长）
    2. 对每个倾角，使用Liu-Jordan模型计算年太阳辐射量
    3. 找到辐射量最大的倾角 → 即为最佳倾角
    4. 返回最佳倾角及其对应的最大辐射量
    
    Liu-Jordan模型公式（公式C.1）：
    I_β = I_b × R_b + I_H × ρ × (1 - cosβ)/2 + I_d × (1 + cosβ)/2
    
    使用场景：
    - 光伏系统最佳安装角度设计
    - 快速评估不同地区的光伏发电潜力
    - 不需要高精度的简化计算场合
    """
    print(f"📊 接收到参数:")
    print(f"   区域={region}")
    print(f"   方位角={pv_array_azimuth_angle}°")
    print(f"   地面反射率={ground_reflectance}")
    print(f"   搜索步长={search_step_size}°")
    
    # 1. 加载CSWD数据
    hourly_data, location_info = load_epw_data(region)
    
    if hourly_data is None or location_info is None:
        raise FileNotFoundError(f"❌ 未找到区域 '{region}' 的CSWD数据，请检查CSWD文件夹路径")
    
    latitude = location_info['latitude']
    longitude = location_info['longitude']
    
    # 2. 遍历倾角搜索最佳值
    tilt_start, tilt_end = 0, 90
    n_steps = int((tilt_end - tilt_start) / search_step_size) + 1
    
    annual_solar_irradiance_on_optimal_tilted_surface = -1.0
    optimal_pv_array_tilt_angle = 0.0
    
    print(f"🔍 开始搜索最佳倾角（基于Liu-Jordan模型）...")
    print(f"   搜索范围: {tilt_start}°~{tilt_end}°，步长: {search_step_size}°")
    
    for i in range(n_steps):
        tilt = tilt_start + i * search_step_size
        
        # 计算当前倾角下的年太阳辐射量
        annual_irradiance = _calculate_solar_irradiance_on_tilted_surface(
            hourly_data, latitude, longitude, tilt, pv_array_azimuth_angle, ground_reflectance, "liu_jordan"
        )
        
        # 更新最大值
        if annual_irradiance > annual_solar_irradiance_on_optimal_tilted_surface:
            annual_solar_irradiance_on_optimal_tilted_surface = annual_irradiance
            optimal_pv_array_tilt_angle = tilt
        
        # 进度显示（每5度显示一次）
        # if i % 5 == 0 or tilt == tilt_end:
        #     print(f"   倾角 {tilt:.1f}°: {annual_irradiance:.1f} kWh/m²")

    print(f"   最佳倾角: {optimal_pv_array_tilt_angle:.1f}°")
    print(f"   最大年辐射量: {annual_solar_irradiance_on_optimal_tilted_surface:.1f} kWh/m²")
    
    # 最佳倾角确定后，只额外计算一次该倾角的完整逐小时辐照度序列。
    # 不改变上面的倾角搜索、年总量及原有两个输出字段。
    _, hourly_solar_irradiance_on_optimal_tilted_surface = (
        _calculate_solar_irradiance_on_tilted_surface(
            hourly_data, latitude, longitude, optimal_pv_array_tilt_angle,
            pv_array_azimuth_angle, ground_reflectance, "liu_jordan", return_hourly=True
        )
    )

    # P2/P3需要完整且同步的逐小时气象输入。
    if len(hourly_data) not in (8760, 8784):
        raise ValueError(f"CSWD逐小时记录数应为8760或8784，实际为{len(hourly_data)}")
    if len(hourly_solar_irradiance_on_optimal_tilted_surface) != len(hourly_data):
        raise ValueError("逐小时倾斜面辐照度与CSWD时间记录数不一致")

    return {
        'optimal_pv_array_tilt_angle': round(optimal_pv_array_tilt_angle, 1),
        'annual_solar_irradiance_on_optimal_tilted_surface': round(annual_solar_irradiance_on_optimal_tilted_surface, 1),
        'hourly_solar_irradiance_on_optimal_tilted_surface': hourly_solar_irradiance_on_optimal_tilted_surface,
        'hourly_ambient_temperature': hourly_data['hourly_ambient_temperature'].astype(float).tolist(),
        'hourly_wind_speed': hourly_data['hourly_wind_speed'].astype(float).tolist()
    }


# 注册函数名称映射
register_name_mapping("calculate_optimal_tilt_angle_and_annual_solar_irradiance_using_cswd_hay_model", "calculate_optimal_tilt_angle_and_annual_solar_irradiance_using_cswd_hay_model")
# register_name_mapping("calculate_optimal_tilt_angle_and_annual_solar_irradiance_using_liujordan_model", "calculate_optimal_tilt_angle_and_annual_solar_irradiance_using_liujordan_model")
