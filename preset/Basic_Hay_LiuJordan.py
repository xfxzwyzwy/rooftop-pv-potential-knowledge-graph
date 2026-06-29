"""
太阳辐射模型库
包含Hay模型和Liu-Jordan模型的核心实现及其依赖的基础计算函数
基于GB/T 42766—2023 附录C
所有函数均不注册，仅供其他模块调用
Generated at: 2025-01-10
"""

from math import sin, cos, radians, degrees, acos, pi


# ========== 基础太阳几何计算函数 ==========

def calculate_day_of_year(month: int, day: int) -> int:
    """
    计算积日（从1月1日开始的天数）
    
    参数：
        month: 月份 (1-12)
        day: 日期 (1-31)
    
    返回：
        积日 n (1-365)
    """
    month_days = [0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    return sum(month_days[:month]) + day


def calculate_hour_angle(local_hour: float, longitude: float, timezone_longitude: float = 120.0) -> float:
    """
    计算时角（基于时区经度）
    
    参数：
        local_hour: 当地小时 (0-23)
        longitude: 当地经度（东经为正）
        timezone_longitude: 时区中心经度，默认120°（北京时间）
    
    返回：
        时角 ω，单位：度
    """
    time_diff_hours = (longitude - timezone_longitude) * 4 / 60
    local_solar_time = local_hour + time_diff_hours
    hour_angle = 15 * (12 - local_solar_time)
    
    if hour_angle > 180:
        hour_angle -= 360
    elif hour_angle < -180:
        hour_angle += 360
    
    return hour_angle


def calculate_solar_declination_angle(n: int) -> float:
    """
    计算太阳赤纬角（公式C.7）
    
    参数：
        n: 积日 (1-365)
    
    返回：
        太阳赤纬角 δ，单位：度
    """
    delta = 23.34 * sin(radians(360 * (284 + n) / 365))
    return delta


def calculate_solar_zenith_angle(phi: float, delta: float, omega: float) -> float:
    """
    计算太阳天顶角（公式C.6）
    
    参数：
        phi: 当地纬度，单位：度（北纬为正）
        delta: 太阳赤纬角，单位：度
        omega: 时角，单位：度
    
    返回：
        太阳天顶角 θ_s，单位：度
    """
    phi_rad = radians(phi)
    delta_rad = radians(delta)
    omega_rad = radians(omega)
    
    cos_theta_s = (cos(delta_rad) * cos(phi_rad) * cos(omega_rad) + 
                   sin(delta_rad) * sin(phi_rad))
    cos_theta_s = max(-1.0, min(1.0, cos_theta_s))
    
    theta_s = degrees(acos(cos_theta_s))
    return theta_s


def calculate_solar_incidence_angle(phi: float, delta: float, beta: float, 
                                    gamma: float, omega: float) -> float:
    """
    计算斜面上的太阳光入射角（公式C.5）
    
    参数：
        phi: 当地纬度，单位：度（北纬为正）
        delta: 太阳赤纬角，单位：度
        beta: 斜面倾角，单位：度（0-90°）
        gamma: 斜面方位角，单位：度（正南为0°，东为负，西为正）
        omega: 时角，单位：度
    
    返回：
        斜面上太阳光入射角 θ，单位：度
    """
    phi_rad = radians(phi)
    delta_rad = radians(delta)
    beta_rad = radians(beta)
    gamma_rad = radians(gamma)
    omega_rad = radians(omega)
    
    term1 = sin(phi_rad) * (sin(delta_rad) * cos(beta_rad) + 
                           cos(delta_rad) * cos(gamma_rad) * cos(omega_rad) * sin(beta_rad))
    term2 = cos(phi_rad) * (cos(delta_rad) * cos(omega_rad) * cos(beta_rad) - 
                           sin(delta_rad) * cos(gamma_rad) * sin(beta_rad))
    term3 = cos(delta_rad) * sin(gamma_rad) * sin(beta_rad) * sin(omega_rad)
    
    cos_theta = term1 + term2 + term3
    cos_theta = max(-1.0, min(1.0, cos_theta))
    
    theta = degrees(acos(cos_theta))
    return theta


def calculate_direct_radiation_ratio(theta: float, theta_s: float) -> float:
    """
    计算倾斜面与水平面的小时直接辐射比（公式C.3）
    
    参数：
        theta: 斜面上太阳光入射角，单位：度
        theta_s: 太阳天顶角，单位：度
    
    返回：
        直接辐射比 R_b，无量纲
    """
    cos_theta = cos(radians(theta))
    cos_theta_s = cos(radians(theta_s))
    
    if abs(cos_theta_s) < 1e-10:
        return 0.0
    
    R_b = cos_theta / cos_theta_s
    return max(0.0, R_b)


def calculate_extraterrestrial_irradiance(n: int, theta_s: float) -> float:
    """
    计算大气层上界小时太阳总辐照量
    
    参数：
        n: 积日 (1-365)
        theta_s: 太阳天顶角，单位：度
    
    返回：
        大气层上界小时辐照量 I_o，单位：kWh/m²
    """
    E_sc = 1.367  # 太阳常数，kW/m²
    r = 1 + 0.034 * cos(2 * pi * n / 365)  # 日地距离修正因子
    cos_theta_s = cos(radians(theta_s))
    I_o = E_sc * r * cos_theta_s
    return max(0, I_o)


def calculate_sky_clearness_factor(I_H: float, I_d: float, I_o: float) -> float:
    """
    计算天空晴朗因子（公式C.4）
    
    参数：
        I_H: 水平面小时总辐照量，单位：kWh/m²
        I_d: 水平面小时散射辐照量，单位：kWh/m²
        I_o: 大气层上界小时太阳总辐照量，单位：kWh/m²
    
    返回：
        天空晴朗因子 f_Hw，无量纲 (0-1)
    """
    I_b = I_H - I_d  # 水平面直接辐照量
    
    if abs(I_o) < 1e-10:
        return 0.0
    
    f_Hw = I_b / I_o
    return max(0.0, min(1.0, f_Hw))


# ========== 核心辐射模型函数 ==========

def calculate_inclined_irradiance_liu_jordan(
    I_H: float,
    I_d: float,
    R_b: float,
    beta: float,
    rho: float
) -> float:
    """
    Liu-Jordan模型：计算斜面小时总辐照量（各向同性散射模型）
    公式C.1: I_β = I_b × R_b + I_H × ρ × (1 - cosβ)/2 + I_d × (1 + cosβ)/2
    
    参数：
        I_H: 水平面小时总辐照量，单位：kWh/m²
        I_d: 水平面小时散射辐照量，单位：kWh/m²
        R_b: 倾斜面与水平面的小时直接辐射比，无量纲
        beta: 斜面倾角，单位：度（0-90°）
        rho: 地面平均反射率，无量纲（通常0.2）
    
    返回：
        斜面小时总辐照量 I_β，单位：kWh/m²
    """
    I_b = max(0, I_H - I_d)  # 水平面直接辐照量
    
    beta_rad = radians(beta)
    cos_beta = cos(beta_rad)
    
    # 直接辐射部分
    direct_part = I_b * R_b
    
    # 地面反射部分
    reflection_part = I_H * rho * ((1 - cos_beta) / 2)
    
    # 散射辐射部分（各向同性模型）
    diffuse_part = I_d * ((1 + cos_beta) / 2)
    
    I_beta = direct_part + reflection_part + diffuse_part
    
    return max(0.0, I_beta)


def calculate_inclined_irradiance_hay(
    I_H: float,
    I_d: float,
    R_b: float,
    beta: float,
    rho: float,
    f_Hw: float
) -> float:
    """
    Hay模型：计算斜面小时总辐照量（各向异性散射模型）
    公式C.2: I_β = I_b × R_b + I_H × ρ × (1 - cosβ)/2 
             + I_d × [f_Hw × R_b + (1 + cosβ)/2 × (1 - f_Hw)]
    
    参数：
        I_H: 水平面小时总辐照量，单位：kWh/m²
        I_d: 水平面小时散射辐照量，单位：kWh/m²
        R_b: 倾斜面与水平面的小时直接辐射比，无量纲
        beta: 斜面倾角，单位：度（0-90°）
        rho: 地面平均反射率，无量纲（通常0.2）
        f_Hw: 天空晴朗因子，无量纲 (0-1)
    
    返回：
        斜面小时总辐照量 I_β，单位：kWh/m²
    """
    I_b = max(0, I_H - I_d)  # 水平面直接辐照量
    
    beta_rad = radians(beta)
    cos_beta = cos(beta_rad)
    
    # 直接辐射部分
    direct_part = I_b * R_b
    
    # 地面反射部分
    reflection_part = I_H * rho * ((1 - cos_beta) / 2)
    
    # 散射辐射部分（各向异性模型）
    # 环天顶散射 + 各向同性散射
    diffuse_part = I_d * (f_Hw * R_b + ((1 + cos_beta) / 2) * (1 - f_Hw))
    
    I_beta = direct_part + reflection_part + diffuse_part
    
    return max(0.0, I_beta)
