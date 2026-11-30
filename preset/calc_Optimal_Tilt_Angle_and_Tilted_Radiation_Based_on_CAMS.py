# -*- coding: utf-8 -*-
"""
CAMS最佳倾角与倾斜面辐射计算算子。

20261123修改：
1. 保留Reader原始15分钟BHI/DHI累计辐射，不再用小时起始时刻代表整小时太阳位置。
2. 对每个15分钟辐射区间，采用1分钟子步长积分太阳几何量。
3. Rb采用区间内斜面/水平面几何投影积分之比，避免日出、日落附近分母趋近0时产生极端值。
4. Hay模型中的大气层外水平辐射I_o按相同15分钟区间积分，保证与BHI/DHI的时间尺度和能量单位一致。
5. 年倾斜面辐射仍按15分钟结果累加；输出给下游算子的小时辐射序列则将4个15分钟结果求和，保持原有输出结构。

不修改Basic_Hay_LiuJordan.py中的通用模型函数；Hay倾斜面辐射公式仍调用原函数。
"""

import os
import sys
import math
from typing import Dict

import numpy as np
import pandas as pd

current_dir = os.path.dirname(os.path.abspath(__file__))
if current_dir not in sys.path:
    sys.path.insert(0, current_dir)

from src.utils.calculator_base import register_operator, register_name_mapping
from Basic_Hay_LiuJordan import calculate_inclined_irradiance_hay
from Basic_CAMS_Reader import load_cams_data


# CAMS Reader输出的每条辐射记录代表一个15分钟累计区间。
_INTERVAL_MINUTES = 15
# 每个15分钟区间划分为15个1分钟子区间，以子区间中点进行太阳几何积分。
_SUBSTEPS_PER_INTERVAL = 15
_SOLAR_CONSTANT_KW_M2 = 1.367
_TIMEZONE_LONGITUDE_DEG = 120.0  # 北京时间标准经线


def _prepare_interval_solar_geometry(
    interval_datetimes: pd.Series,
    latitude: float,
    longitude: float,
    substeps_per_interval: int = _SUBSTEPS_PER_INTERVAL,
):
    """预计算每个15分钟区间内的太阳几何量及区间大气层外水平辐射。

    太阳时角、赤纬角、天顶角和入射角公式与Basic_Hay_LiuJordan.py保持一致。
    区别是对每个15分钟区间内部进行数值积分，而不是用区间起始时刻代表整个区间。
    """
    times = pd.to_datetime(interval_datetimes)
    if times.isna().any():
        raise ValueError("CAMS 15分钟辐射数据的datetime存在无效时间。")

    # 验证区间起始时刻连续且间隔为15分钟。
    time_index = pd.DatetimeIndex(times)
    if time_index.has_duplicates:
        raise ValueError("CAMS 15分钟辐射数据存在重复datetime。")
    diffs = time_index.to_series().diff().dropna()
    if not (diffs == pd.Timedelta(minutes=_INTERVAL_MINUTES)).all():
        bad = diffs[diffs != pd.Timedelta(minutes=_INTERVAL_MINUTES)].head(5)
        raise ValueError(
            "CAMS辐射数据不是连续的15分钟区间，停止倾斜面计算。"
            f"异常间隔示例：{bad.to_dict()}"
        )

    if substeps_per_interval <= 0:
        raise ValueError("substeps_per_interval必须大于0。")

    # 每个子区间的中点时刻。15个子区间对应每个子步长1分钟。
    offsets_hours = (
        (np.arange(substeps_per_interval, dtype=float) + 0.5)
        * (_INTERVAL_MINUTES / substeps_per_interval)
        / 60.0
    )

    base_hour = (
        times.dt.hour.to_numpy(dtype=float)
        + times.dt.minute.to_numpy(dtype=float) / 60.0
        + times.dt.second.to_numpy(dtype=float) / 3600.0
    )
    local_hour = base_hour[:, None] + offsets_hours[None, :]

    day_of_year = times.dt.dayofyear.to_numpy(dtype=float)[:, None]

    # 与Basic_Hay_LiuJordan.calculate_hour_angle一致：按北京时间120°标准经线修正。
    longitude_time_correction = (longitude - _TIMEZONE_LONGITUDE_DEG) * 4.0 / 60.0
    omega = 15.0 * (12.0 - (local_hour + longitude_time_correction))
    omega = np.where(omega > 180.0, omega - 360.0, omega)
    omega = np.where(omega < -180.0, omega + 360.0, omega)
    omega_rad = np.deg2rad(omega)

    # 与Basic_Hay_LiuJordan.calculate_solar_declination_angle一致。
    delta_deg = 23.34 * np.sin(np.deg2rad(360.0 * (284.0 + day_of_year) / 365.0))
    delta_rad = np.deg2rad(delta_deg)

    phi_rad = math.radians(float(latitude))
    cos_phi = math.cos(phi_rad)
    sin_phi = math.sin(phi_rad)

    # 与Basic_Hay_LiuJordan.calculate_solar_zenith_angle一致。
    cos_theta_s_raw = (
        np.cos(delta_rad) * cos_phi * np.cos(omega_rad)
        + np.sin(delta_rad) * sin_phi
    )
    cos_theta_s_raw = np.clip(cos_theta_s_raw, -1.0, 1.0)

    # 太阳位于地平线以下时，不计入水平面几何积分。
    cos_theta_s = np.maximum(cos_theta_s_raw, 0.0)

    # 大气层外辐射按同一15分钟区间积分，单位kWh/m²。
    # E0与原Hay基础函数使用相同的日地距离修正表达式。
    eccentricity_correction = 1.0 + 0.034 * np.cos(
        2.0 * np.pi * day_of_year / 365.0
    )
    substep_hours = (_INTERVAL_MINUTES / 60.0) / substeps_per_interval
    io_interval = (
        _SOLAR_CONSTANT_KW_M2
        * np.sum(eccentricity_correction * cos_theta_s, axis=1)
        * substep_hours
    )

    return {
        "times": time_index,
        "omega_rad": omega_rad,
        "delta_rad": delta_rad,
        "cos_theta_s": cos_theta_s,
        "io_interval": io_interval,
        "cos_phi": cos_phi,
        "sin_phi": sin_phi,
    }


def _calculate_interval_rb(
    geometry: dict,
    tilt: float,
    azimuth: float,
) -> np.ndarray:
    """计算每个15分钟区间的直接辐射比Rb。

    Rb = 区间内 max(cos(theta), 0) 的积分 / 区间内 max(cos(theta_s), 0) 的积分。
    太阳位于地平线以下时不参与积分。该区间积分比值避免在日出/日落时
    直接使用某个瞬时cos(theta_s)作为分母而产生极端Rb。
    """
    omega_rad = geometry["omega_rad"]
    delta_rad = geometry["delta_rad"]
    cos_theta_s = geometry["cos_theta_s"]
    cos_phi = geometry["cos_phi"]
    sin_phi = geometry["sin_phi"]

    beta_rad = math.radians(float(tilt))
    gamma_rad = math.radians(float(azimuth))
    cos_beta = math.cos(beta_rad)
    sin_beta = math.sin(beta_rad)
    cos_gamma = math.cos(gamma_rad)
    sin_gamma = math.sin(gamma_rad)

    # 与Basic_Hay_LiuJordan.calculate_solar_incidence_angle中的公式一致，向量化计算。
    term1 = sin_phi * (
        np.sin(delta_rad) * cos_beta
        + np.cos(delta_rad) * cos_gamma * np.cos(omega_rad) * sin_beta
    )
    term2 = cos_phi * (
        np.cos(delta_rad) * np.cos(omega_rad) * cos_beta
        - np.sin(delta_rad) * cos_gamma * sin_beta
    )
    term3 = (
        -np.cos(delta_rad) * sin_gamma * sin_beta * np.sin(omega_rad)
    )

    cos_theta = np.clip(term1 + term2 + term3, -1.0, 1.0)

    # 仅在太阳位于地平线以上且斜面正面受光时计入投影积分。
    cos_theta_incident = np.where(
        cos_theta_s > 0.0,
        np.maximum(cos_theta, 0.0),
        0.0,
    )

    numerator = np.sum(cos_theta_incident, axis=1)
    denominator = np.sum(cos_theta_s, axis=1)

    rb = np.zeros_like(numerator, dtype=float)
    np.divide(numerator, denominator, out=rb, where=denominator > 1e-12)
    return rb


def _calculate_cams_tilted_irradiance(
    interval_data,
    latitude,
    longitude,
    tilt,
    azimuth,
    albedo,
    return_hourly=False,
    hourly_datetimes=None,
    geometry=None,
):
    """基于15分钟累计辐射计算某一倾角的全年倾斜面辐射。

    参数interval_data必须包含：datetime（15分钟区间起始时刻）、GHI、DHI。
    GHI、DHI均为该15分钟区间累计辐射，单位kWh/m²。

    return_hourly=True时，必须提供hourly_datetimes；函数将每小时4个15分钟
    倾斜面辐射结果求和，并按hourly_datetimes顺序返回Wh/m²小时序列，
    以保持原算子下游输出结构不变。
    """
    required = {"datetime", "GHI", "DHI"}
    missing = required.difference(interval_data.columns)
    if missing:
        raise KeyError(f"15分钟辐射数据缺少字段：{sorted(missing)}")

    ghi = pd.to_numeric(interval_data["GHI"], errors="raise").to_numpy(dtype=float)
    dhi = pd.to_numeric(interval_data["DHI"], errors="raise").to_numpy(dtype=float)
    if not np.isfinite(ghi).all() or not np.isfinite(dhi).all():
        raise ValueError("CAMS 15分钟GHI/DHI存在非有限数值。")
    if (ghi < -1e-10).any() or (dhi < -1e-10).any():
        raise ValueError("CAMS 15分钟GHI/DHI存在负值，停止倾斜面计算。")

    if geometry is None:
        geometry = _prepare_interval_solar_geometry(
            interval_data["datetime"], latitude, longitude
        )
    rb = _calculate_interval_rb(geometry, tilt, azimuth)

    # 水平面直接辐射能量与区间大气层外水平辐射均为同一15分钟区间累计量。
    bhi = np.maximum(ghi - dhi, 0.0)
    io_interval = geometry["io_interval"]
    f_hw = np.zeros_like(bhi, dtype=float)
    np.divide(bhi, io_interval, out=f_hw, where=io_interval > 1e-12)
    f_hw = np.clip(f_hw, 0.0, 1.0)

    tilted_interval = np.fromiter(
        (
            calculate_inclined_irradiance_hay(
                float(ghi_i),
                float(dhi_i),
                float(rb_i),
                float(tilt),
                float(albedo),
                float(fhw_i),
            )
            for ghi_i, dhi_i, rb_i, fhw_i in zip(ghi, dhi, rb, f_hw)
        ),
        dtype=float,
        count=len(ghi),
    )

    annual_total = float(np.sum(tilted_interval))
    if not return_hourly:
        return annual_total

    if hourly_datetimes is None:
        raise ValueError(
            "return_hourly=True时必须提供hourly_datetimes，"
            "用于将15分钟辐射汇总为原有逐小时输出。"
        )

    interval_times = pd.DatetimeIndex(geometry["times"])
    hourly_bins = interval_times.floor("h")
    interval_result = pd.DataFrame({
        "hour_start": hourly_bins,
        "tilted_kWh_m2": tilted_interval,
    })

    counts = interval_result.groupby("hour_start").size()
    if not (counts == 4).all():
        bad = counts[counts != 4].head(10).to_dict()
        raise ValueError(
            "部分小时并非恰好包含4条15分钟辐射记录，无法生成完整逐小时输出。"
            f"异常小时示例：{bad}"
        )

    hourly_tilted = interval_result.groupby("hour_start")["tilted_kWh_m2"].sum()
    expected_times = pd.DatetimeIndex(pd.to_datetime(hourly_datetimes))
    hourly_tilted = hourly_tilted.reindex(expected_times)
    if hourly_tilted.isna().any():
        missing_times = expected_times[hourly_tilted.isna()][:10].tolist()
        raise ValueError(f"15分钟倾斜面辐射无法匹配以下小时：{missing_times}")

    # 原算子逐小时输出使用Wh/m²；这里先汇总4个15分钟kWh/m²，再换算为Wh/m²。
    hourly_values_wh = (hourly_tilted.to_numpy(dtype=float) * 1000.0).tolist()
    return annual_total, hourly_values_wh


@register_operator
def calculate_optimal_tilt_angle_and_annual_solar_irradiance_using_cams_hay_model(
    region: str,
    year: int = 2024,
    pv_array_azimuth_angle: float = 0.0,
    ground_reflectance: float = 0.2,
    search_step_size: float = 1.0,
) -> Dict:
    """使用CAMS 15分钟辐射数据和Hay模型搜索全年最佳倾角。"""
    if search_step_size <= 0:
        raise ValueError("search_step_size必须大于0。")

    # 20261123修改：一次读取同时获取原有逐小时气象/输出数据和15分钟辐射数据。
    hourly_data, location_info, radiation_15min = load_cams_data(
        region=region,
        year=year,
        return_15min=True,
    )
    if hourly_data is None or location_info is None or radiation_15min is None:
        raise FileNotFoundError(
            f"未找到区域'{region}'、年份{year}对应的CAMS数据。"
        )

    latitude = float(location_info["latitude"])
    longitude = float(location_info["longitude"])

    expected_hours = len(hourly_data)
    expected_steps = expected_hours * 4
    if len(radiation_15min) != expected_steps:
        raise ValueError(
            f"CAMS 15分钟辐射应有{expected_steps}条记录，"
            f"实际为{len(radiation_15min)}条。"
        )

    # 太阳几何与15分钟区间I_o不随候选倾角变化，只预计算一次。
    interval_geometry = _prepare_interval_solar_geometry(
        radiation_15min["datetime"], latitude, longitude
    )

    best_annual = -1.0
    best_tilt = 0.0
    tilt = 0.0
    while tilt <= 90.0 + 1e-9:
        annual = _calculate_cams_tilted_irradiance(
            radiation_15min,
            latitude,
            longitude,
            tilt,
            pv_array_azimuth_angle,
            ground_reflectance,
            False,
            geometry=interval_geometry,
        )
        if annual > best_annual:
            best_annual = annual
            best_tilt = tilt
        tilt += search_step_size

    # 最优倾角下重新计算，并按原有接口汇总成逐小时Wh/m²序列。
    _, hourly_tilted = _calculate_cams_tilted_irradiance(
        radiation_15min,
        latitude,
        longitude,
        best_tilt,
        pv_array_azimuth_angle,
        ground_reflectance,
        True,
        hourly_datetimes=hourly_data["datetime"],
        geometry=interval_geometry,
    )

    if len(hourly_tilted) != len(hourly_data):
        raise ValueError("逐小时倾斜面辐射记录数与CAMS逐小时输入记录数不一致。")
    if not (
        len(hourly_tilted)
        == len(hourly_data["hourly_ambient_temperature"])
        == len(hourly_data["hourly_wind_speed"])
    ):
        raise ValueError("CAMS逐小时辐射、气温和风速序列长度不一致。")

    return {
        "optimal_pv_array_tilt_angle": round(best_tilt, 1),
        "annual_solar_irradiance_on_optimal_tilted_surface": round(best_annual, 1),
        "hourly_solar_irradiance_on_optimal_tilted_surface": hourly_tilted,
        "hourly_ambient_temperature": hourly_data["hourly_ambient_temperature"].astype(float).tolist(),
        "hourly_wind_speed": hourly_data["hourly_wind_speed"].astype(float).tolist(),
    }


register_name_mapping(
    "calculate_optimal_tilt_angle_and_annual_solar_irradiance_using_cams_hay_model",
    "calculate_optimal_tilt_angle_and_annual_solar_irradiance_using_cams_hay_model",
)
