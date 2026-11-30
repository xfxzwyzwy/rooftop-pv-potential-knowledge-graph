# -*- coding: utf-8 -*-
"""
CAMS辐射数据读取器。
读取BHI、DHI月度NC文件，生成区域面积加权逐小时辐射数据。
"""
import os
import glob
from typing import Optional, Dict, Tuple

import numpy as np
import pandas as pd
import xarray as xr

from src.utils.region_mapper import get_region_mapper
from src.utils.region_disambiguator import RegionDisambiguator
import psycopg2
from config import get_config
from shapely import wkb
from shapely.geometry import Polygon
from shapely.ops import transform as shapely_transform
from pyproj import Transformer
db_config = get_config()['postgis_db_config']
current_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "basic")
EXCEL_PATH = os.path.join(current_dir, "行政区划.xlsx")
DEFAULT_CAMS_FOLDER = os.path.join(current_dir, "CAMS")
DEFAULT_YEAR = 2024

# CAMS区域目录下的两个数据子目录：辐射与气象
CAMS_SOLAR_FOLDER_NAME = "solar_radiation"
CAMS_METEOROLOGY_FOLDER_NAME = "meteorology"


def _get_region_info(region: str) -> Optional[Dict]:
    """优先使用step1消歧结果；否则沿用EPW的RegionDisambiguator流程。"""
    region_info = None
    try:
        import sys
        module_name = "src.KGApplicationSteps.step3_path_execution"
        if module_name in sys.modules:
            step_module = sys.modules[module_name]
            if hasattr(step_module, "_current_parameter_registry"):
                registry = step_module._current_parameter_registry
                if hasattr(registry, "context") and registry.context:
                    region_info = registry.context.get("region_info")
                    if region_info:
                        print(f"✓ 使用step1已消歧的地区：{region_info.get('display_name', region)}")
    except Exception:
        pass

    if not region_info:
        print(f"⚠️ 未找到step1已消歧信息，重新识别地区：{region}")
        mapper = get_region_mapper(excel_path=EXCEL_PATH)
        disambiguator = RegionDisambiguator(mapper)
        region_info = disambiguator.disambiguate(region)
    return region_info
def _get_admin_boundary(region_info: dict):
    """
    从PostGIS行政区划表中读取目标行政区边界。
    行政区划表和字段沿用query_buildingArea.py。
    行政区划几何统一为EPSG:4326。
    """

    level = region_info["level"]

    if level == "county":
        admin_table = "county"
        field_name = "县级"

    elif level == "city":
        if region_info.get("is_direct_city"):
            admin_table = "province"
            field_name = "省"
        else:
            admin_table = "city"
            field_name = "地级"

    elif level == "province":
        admin_table = "province"
        field_name = "省"

    else:
        raise ValueError(f"不支持的行政级别：{level}")

    standard_name = region_info["standard_name"]

    db_config = get_config()["postgis_db_config"]

    conn = psycopg2.connect(**db_config)

    try:
        with conn.cursor() as cursor:
            sql = f"""
                SELECT ST_AsBinary(ST_Union(wkb_geometry))
                FROM {admin_table}
                WHERE "{field_name}" = %s
            """

            cursor.execute(sql, (standard_name,))
            result = cursor.fetchone()

        if not result or result[0] is None:
            raise ValueError(
                f"PostGIS中未找到行政区边界：{standard_name}"
            )

        boundary = wkb.loads(bytes(result[0]))

        if boundary.is_empty:
            raise ValueError(f"行政区边界为空：{standard_name}")

        print(
            f"✓ 已从PostGIS获取行政区边界："
            f"{standard_name}，行政级别：{level}"
        )

        return boundary

    finally:
        conn.close()
def _build_admin_grid_weights(
    latitude,
    longitude,
    admin_boundary
):
    """
    计算每个ERA5-Land格网与目标行政区的相交面积。
    返回二维面积权重数组，单位：平方米。
    """

    latitudes = np.asarray(latitude, dtype=float)
    longitudes = np.asarray(longitude, dtype=float)

    if latitudes.ndim != 1 or longitudes.ndim != 1:
        raise ValueError("目前只支持一维经纬度坐标。")

    if len(latitudes) < 2 or len(longitudes) < 2:
        raise ValueError("气象格网数量不足。")

    def get_edges(values):
        middle = (values[:-1] + values[1:]) / 2

        first = values[0] - (values[1] - values[0]) / 2
        last = values[-1] + (values[-1] - values[-2]) / 2

        return np.concatenate(([first], middle, [last]))

    lat_edges = get_edges(latitudes)
    lon_edges = get_edges(longitudes)

    # 转换至等面积投影，确保相交面积具有可比性。
    transformer = Transformer.from_crs(
        "EPSG:4326",
        "EPSG:6933",
        always_xy=True
    )

    projected_boundary = shapely_transform(
        transformer.transform,
        admin_boundary
    )

    weights = np.zeros(
        (len(latitudes), len(longitudes)),
        dtype=np.float64
    )

    for i in range(len(latitudes)):
        for j in range(len(longitudes)):

            west = min(lon_edges[j], lon_edges[j + 1])
            east = max(lon_edges[j], lon_edges[j + 1])

            south = min(lat_edges[i], lat_edges[i + 1])
            north = max(lat_edges[i], lat_edges[i + 1])

            cell = Polygon([
                (west, south),
                (east, south),
                (east, north),
                (west, north),
                (west, south)
            ])

            projected_cell = shapely_transform(
                transformer.transform,
                cell
            )

            intersection = projected_cell.intersection(
                projected_boundary
            )

            if not intersection.is_empty:
                weights[i, j] = intersection.area

    if weights.sum() <= 0:
        raise ValueError("行政区边界与气象格网没有有效相交区域。")


    return weights
def find_cams_folder(
    region: str,
    year: int = DEFAULT_YEAR,
    cams_root: str = DEFAULT_CAMS_FOLDER,
) -> Optional[str]:
    """
    按EPW的行政区拼音优先级查找CAMS目录。
    目录格式：<拼音>_<年份>，例如Shanghai_2024。
    县级先查所属市再查所属省；市级查市拼音；省级查省拼音。
    """
    if not os.path.isdir(cams_root):
        raise FileNotFoundError(f"CAMS根目录不存在：{cams_root}")

    region_info = _get_region_info(region)
    if not region_info:
        print("⚠️ 地名消歧失败或用户取消。")
        return None

    search_pinyins = []
    level = region_info.get("level")
    if level == "county":
        if region_info.get("pinyin_city"):
            search_pinyins.append((region_info["pinyin_city"], "市级"))
        if region_info.get("pinyin_province"):
            search_pinyins.append((region_info["pinyin_province"], "省级"))
    elif level == "city":
        if region_info.get("pinyin_city"):
            search_pinyins.append((region_info["pinyin_city"], "市级"))
    elif level == "province":
        if region_info.get("pinyin_province"):
            search_pinyins.append((region_info["pinyin_province"], "省级"))

    if not search_pinyins:
        print(f"⚠️ 无法获取区域'{region}'的拼音信息。")
        return None

    available_dirs = [
        p for p in glob.glob(os.path.join(cams_root, "*")) if os.path.isdir(p)
    ]
    for pinyin, level_name in search_pinyins:
        expected = f"{pinyin}_{year}".lower()
        matches = [
            p for p in available_dirs
            if os.path.basename(p).lower() == expected
        ]
        if matches:
            selected = sorted(matches)[0]
            print(f"✓ 找到CAMS目录：{selected}（{level_name}拼音匹配）")
            return selected
        print(f"⏭️ 未找到{pinyin}_{year}（{level_name}），继续尝试。")

    print(f"⚠️ 未找到区域'{region}'、年份{year}对应的CAMS目录。")
    print("可用目录：")
    for p in available_dirs[:20]:
        print(f" - {os.path.basename(p)}")
    return None


def _find_month_file(kind: str, year: int, month: int, folder: str) -> str:
    pattern = os.path.join(folder, f"*{kind}*observed_cloud_{year}_{month:02d}*.nc")
    matches = sorted(glob.glob(pattern))
    if len(matches) != 1:
        raise FileNotFoundError(
            f"{kind} {year}-{month:02d}：预期1个NC文件，找到{len(matches)}个：{matches}"
        )
    return matches[0]


def _find_data_variable(ds: xr.Dataset, kind: str) -> str:
    expected = {
        "BHI": "beam_horizontal_irradiation",
        "DHI": "diffuse_horizontal_irradiation",
    }[kind.upper()]
    if expected in ds.data_vars:
        return expected
    candidates = [n for n in ds.data_vars if kind.lower() in n.lower()]
    if len(candidates) == 1:
        return candidates[0]
    if len(ds.data_vars) == 1:
        return list(ds.data_vars)[0]
    raise ValueError(f"无法识别{kind}变量，数据变量为：{list(ds.data_vars)}")


def _time_dim(da):
    for name in ("time", "valid_time"):
        if name in da.dims:
            return name
    raise ValueError(f"未找到time/valid_time维度：{da.dims}")


def _coord_name(da, candidates, label):
    for name in candidates:
        if name in da.coords:
            return name
    raise ValueError(f"NC文件中未找到{label}坐标。")


def _to_kwh_per_step(da, kind):
    units_raw = str(da.attrs.get("units", ""))
    units = units_raw.lower().replace(" ", "").replace("^", "")
    if "kwh" in units:
        out = da
    elif "wh" in units:
        out = da / 1000.0
    elif "joule" in units or "j" in units:
        out = da / 3.6e6
    elif "w" in units:
        td = _time_dim(da)
        times = pd.to_datetime(da[td].values)
        if len(times) < 2:
            raise ValueError(f"{kind}时间点不足，无法推断积分间隔。")
        dt_hours = np.diff(times).astype("timedelta64[s]").astype(float) / 3600
        dt_hours = np.append(dt_hours, np.median(dt_hours))
        dt = xr.DataArray(dt_hours, dims=[td], coords={td: da[td]})
        out = da * dt / 1000.0
    else:
        raise ValueError(f"{kind}单位无法识别：{units_raw}，停止计算。")
    out.attrs["original_units"] = units_raw
    return out


def _read_month(kind, year, month, folder, admin_boundary):
    path = _find_month_file(kind, year, month, folder)

    with xr.open_dataset(path) as ds:
        da = ds[_find_data_variable(ds, kind)].load()
    td = _time_dim(da)
    lat_name = _coord_name(da, ("latitude", "lat", "Latitude", "LAT"), "纬度")
    lon_name = _coord_name(da, ("longitude", "lon", "Longitude", "LON"), "经度")
    da = _to_kwh_per_step(da, kind)

    # 使用目标行政区边界与辐射格网的实际相交面积作为权重
    area_weights = _build_admin_grid_weights(
        da[lat_name].values,
        da[lon_name].values,
        admin_boundary
    )

    weights = xr.DataArray(
        area_weights,
        dims=(lat_name, lon_name),
        coords={
            lat_name: da[lat_name],
            lon_name: da[lon_name]
        }
    )

    spatial_dims = [lat_name, lon_name]

    regional = da.weighted(weights).mean(
        dim=spatial_dims,
        skipna=True
    )

    # 保留原有代表性位置输出
    location = {
        "latitude": float(da[lat_name].mean().values),
        "longitude": float(da[lon_name].mean().values),
    }
    return regional, location, td



def _find_meteorology_month_files(year: int, folder: str) -> Dict[int, str]:
    """
    扫描气象目录中的NC文件，根据文件内部valid_time/time识别月份。
    不依赖文件名；每个月必须恰好对应一个文件。
    """
    if not os.path.isdir(folder):
        raise FileNotFoundError(f"CAMS气象数据目录不存在：{folder}")

    files = sorted(glob.glob(os.path.join(folder, "*.nc")))
    if not files:
        files = sorted(glob.glob(os.path.join(folder, "**", "*.nc"), recursive=True))
    if not files:
        raise FileNotFoundError(f"CAMS气象目录中没有NC文件：{folder}")

    month_files = {}
    for path in files:
        with xr.open_dataset(path, decode_times=True) as ds:
            time_name = None
            for candidate in ("valid_time", "time"):
                if candidate in ds.coords or candidate in ds.variables:
                    time_name = candidate
                    break
            if time_name is None:
                raise ValueError(f"气象文件缺少valid_time/time坐标：{path}")

            times = pd.to_datetime(ds[time_name].values, utc=True)
            if len(times) == 0:
                raise ValueError(f"气象文件时间坐标为空：{path}")

            months = sorted(set((int(t.year), int(t.month)) for t in times))
            if len(months) != 1:
                raise ValueError(
                    f"气象文件应只包含一个月份，实际包含{months}：{path}"
                )
            file_year, month = months[0]
            if file_year != year:
                continue
            if month in month_files:
                raise ValueError(
                    f"CAMS气象数据{year}-{month:02d}存在多个文件："
                    f"{month_files[month]}；{path}"
                )
            month_files[month] = path

    missing = [m for m in range(1, 13) if m not in month_files]
    if missing:
        raise FileNotFoundError(
            f"CAMS气象数据缺少{year}年月份：{missing}；目录：{folder}"
        )
    return month_files


def _read_meteorology_month(
    path: str,
    year: int,
    month: int,
    admin_boundary
) -> pd.DataFrame:
    """
    读取一个月的ERA5-Land气象数据。
    t2m转为摄氏度；先在格网层面计算风速，再按照行政区相交面积加权平均。
    ERA5-Land valid_time按UTC解释，输出转换为Asia/Shanghai本地时间。
    """
    with xr.open_dataset(path, decode_times=True) as ds:
        required = ("t2m", "u10", "v10")
        missing = [name for name in required if name not in ds.data_vars]
        if missing:
            raise ValueError(f"气象文件缺少变量{missing}：{path}")

        time_name = next(
            (name for name in ("valid_time", "time")
             if name in ds.coords or name in ds.variables),
            None
        )
        if time_name is None:
            raise ValueError(f"气象文件缺少valid_time/time坐标：{path}")

        lat_name = next(
            (name for name in ("latitude", "lat")
             if name in ds.coords or name in ds.variables),
            None
        )
        lon_name = next(
            (name for name in ("longitude", "lon")
             if name in ds.coords or name in ds.variables),
            None
        )
        if lat_name is None or lon_name is None:
            raise ValueError(f"气象文件缺少经纬度坐标：{path}")

        t2m = ds["t2m"].load()
        u10 = ds["u10"].load()
        v10 = ds["v10"].load()

    for name, da in (("t2m", t2m), ("u10", u10), ("v10", v10)):
        if time_name not in da.dims:
            raise ValueError(f"{name}不包含时间维度{time_name}：{path}")
        if lat_name not in da.dims or lon_name not in da.dims:
            raise ValueError(f"{name}缺少纬度或经度维度：{path}")

    # 检查三个变量的时间和空间坐标完全一致。
    t2m, u10, v10 = xr.align(t2m, u10, v10, join="exact")

    # 温度单位转换：本批数据单位为K。
    temp_units = str(t2m.attrs.get("units", t2m.attrs.get("GRIB_units", ""))).lower()
    if temp_units in ("k", "kelvin"):
        temperature = t2m - 273.15
    elif temp_units in ("°c", "degc", "c", "degree_celsius", "degrees_celsius"):
        temperature = t2m
    else:
        raise ValueError(f"无法识别t2m温度单位：{temp_units!r}，文件：{path}")

    # 风速先逐格网计算，再按区域面积权重汇总，避免先平均U/V导致方向抵消。
    wind_speed_grid = np.sqrt(u10 ** 2 + v10 ** 2)

    # 使用行政区边界与气象格网的实际相交面积作为权重。
    area_weights = _build_admin_grid_weights(
        temperature[lat_name].values,
        temperature[lon_name].values,
        admin_boundary
    )

    weights = xr.DataArray(
        area_weights,
        dims=(lat_name, lon_name),
        coords={
            lat_name: temperature[lat_name],
            lon_name: temperature[lon_name]
        }
    )

    spatial_dims = [lat_name, lon_name]

    regional_temp = temperature.weighted(weights).mean(
        dim=spatial_dims,
        skipna=True
    )

    regional_wind = wind_speed_grid.weighted(weights).mean(
        dim=spatial_dims,
        skipna=True
    )
    regional_temp, regional_wind = xr.align(
        regional_temp, regional_wind, join="exact"
    )

    # ERA5-Land valid_time按UTC解释。先在UTC下核对文件月份和小时轴，
    # 再转换为北京时间；转换后月末会自然延伸到次月1日，不应按本地月份截断。
    utc_times = pd.DatetimeIndex(
        pd.to_datetime(regional_temp[time_name].values, utc=True)
    )
    expected = (
        pd.Timestamp(year=year, month=month, day=1).days_in_month * 24
    )
    expected_utc = pd.date_range(
        f"{year}-{month:02d}-01 00:00:00",
        periods=expected,
        freq="h",
        tz="UTC"
    )
    if not utc_times.equals(expected_utc):
        raise ValueError(
            f"CAMS气象数据UTC时间轴不完整或与目标月份{year}-{month:02d}不一致：{path}"
        )

    local_times = utc_times.tz_convert("Asia/Shanghai").tz_localize(None)
    frame = pd.DataFrame({
        "datetime": local_times,
        "hourly_ambient_temperature": np.asarray(regional_temp.values).reshape(-1),
        "hourly_wind_speed": np.asarray(regional_wind.values).reshape(-1),
    }).sort_values("datetime")

    if frame["datetime"].duplicated().any():
        raise ValueError(f"CAMS气象数据存在重复时间：{path}")

    if frame[["hourly_ambient_temperature", "hourly_wind_speed"]].isna().any().any():
        raise ValueError(
            f"CAMS气象区域平均结果存在缺失值：{year}-{month:02d}，文件：{path}"
        )
    if (frame["hourly_wind_speed"] < 0).any():
        raise ValueError(f"CAMS风速出现负值：{path}")

    return frame

def load_cams_data(
    region: str,
    year: int = DEFAULT_YEAR,
    cams_root: str = DEFAULT_CAMS_FOLDER,
    cams_folder: Optional[str] = None,
    return_15min: bool = False,
) -> tuple:
    """
    读取区域对应年份的CAMS全年辐射与气象数据，默认输出逐小时DataFrame。
    输出列与EPW逐小时数据保持一致：
    datetime、GHI、DHI、hourly_ambient_temperature、hourly_wind_speed，
    以及year、month、day、hour。

    20261123修改：return_15min=True时，额外返回第三个DataFrame，
    包含原始15分钟区域面积加权辐射数据（datetime为区间起始时刻，
    BHI/DHI/GHI单位均为kWh/m²/15min）。默认False时，原有调用和返回结构不变。
    """
    if cams_folder is None:
        cams_folder = find_cams_folder(region, year, cams_root)
    if not cams_folder:
        return (None, None, None) if return_15min else (None, None)

    # 区域目录下分别存放辐射与气象数据。
    solar_folder = os.path.join(cams_folder, CAMS_SOLAR_FOLDER_NAME)
    meteorology_folder = os.path.join(cams_folder, CAMS_METEOROLOGY_FOLDER_NAME)

    # ==================== 原有辐射读取与处理逻辑：保持不变 ====================
    bhi_list, dhi_list = [], []
    location_info = None
    common_td = None

    # 获取目标行政区边界，供辐射和气象数据共同使用
    region_info = _get_region_info(region)

    if not region_info:
        raise ValueError(f"无法识别行政区：{region}")

    admin_boundary = _get_admin_boundary(region_info)

    for month in range(1, 13):
        # print(f"读取CAMS {year}-{month:02d}：BHI、DHI")

        bhi, loc, td = _read_month(
            "BHI", year, month, solar_folder, admin_boundary
        )

        dhi, _, dhi_td = _read_month(
            "DHI", year, month, solar_folder, admin_boundary
        )
        if td != dhi_td:
            raise ValueError(f"{year}-{month:02d} BHI/DHI时间维度不一致。")
        if common_td is None:
            common_td = td
        elif common_td != td:
            raise ValueError("不同月份NC文件的时间维度名称不一致。")
        bhi, dhi = xr.align(bhi, dhi, join="exact")
        bhi_list.append(bhi)
        dhi_list.append(dhi)
        if location_info is None:
            location_info = loc

    bhi_all = xr.concat(bhi_list, dim=common_td).sortby(common_td)
    dhi_all = xr.concat(dhi_list, dim=common_td).sortby(common_td)
    bhi_all, dhi_all = xr.align(bhi_all, dhi_all, join="exact")

    utc_times = pd.to_datetime(bhi_all[common_td].values, utc=True)
    # NC时间戳表示15分钟累计辐射区间的结束时刻，
    # 回拨15分钟，转换为区间开始时刻后再进行逐小时汇总。
    local_starts = (
        utc_times.tz_convert("Asia/Shanghai").tz_localize(None)
        - pd.Timedelta(minutes=15)
    )
    frame = pd.DataFrame({
        "datetime": local_starts,
        "BHI": np.asarray(bhi_all.values).reshape(-1),
        "DHI": np.asarray(dhi_all.values).reshape(-1),
    }).sort_values("datetime").set_index("datetime")

    # 20261123修改：在小时汇总前保留原始15分钟辐射数据。
    # 每条记录表示datetime开始的15分钟区间累计辐射，单位kWh/m²。
    radiation_15min = None
    if return_15min:
        if frame.index.has_duplicates:
            duplicated = frame.index[frame.index.duplicated()].unique()[:5]
            raise ValueError(f"CAMS 15分钟辐射存在重复时间戳：{list(duplicated)}")

        time_diffs = frame.index.to_series().diff().dropna()
        if not (time_diffs == pd.Timedelta(minutes=15)).all():
            bad = time_diffs[time_diffs != pd.Timedelta(minutes=15)].head(5)
            raise ValueError(
                "CAMS辐射时间序列不是连续的15分钟间隔，不能进行15分钟倾斜面计算。"
                f"异常间隔示例：{bad.to_dict()}"
            )

        radiation_15min = frame.reset_index().copy()
        if radiation_15min[["BHI", "DHI"]].isna().any().any():
            raise ValueError("CAMS原始15分钟BHI/DHI存在缺失值，停止倾斜面计算。")
        if not np.isfinite(radiation_15min[["BHI", "DHI"]].to_numpy(dtype=float)).all():
            raise ValueError("CAMS原始15分钟BHI/DHI存在非有限数值，停止倾斜面计算。")
        radiation_15min["GHI"] = radiation_15min["BHI"] + radiation_15min["DHI"]
        expected_steps = (8784 if pd.Timestamp(year=year, month=12, day=31).is_leap_year else 8760) * 4
        if len(radiation_15min) != expected_steps:
            raise ValueError(
                f"CAMS 15分钟辐射记录数应为{expected_steps}，实际为{len(radiation_15min)}。"
            )

    hourly = frame.resample("1h", label="left", closed="left").sum(min_count=1)
    hourly["GHI"] = hourly["BHI"] + hourly["DHI"]
    hourly = hourly.reset_index()

    expected = 8784 if pd.Timestamp(year=year, month=12, day=31).is_leap_year else 8760
    if len(hourly) != expected:
        raise ValueError(
            f"CAMS年度小时数应为{expected}，实际为{len(hourly)}。"
            "请核查月度文件完整性、时间戳定义和时间覆盖。"
        )
    if hourly[["GHI", "DHI"]].isna().any().any():
        raise ValueError("CAMS逐小时辐射存在缺失值，停止计算。")
    # ==================== 原有辐射读取与处理逻辑结束 ====================
    # ==================== 新增：读取全年逐小时气温和风速 ====================
    meteorology_files = _find_meteorology_month_files(year, meteorology_folder)
    meteorology_frames = []
    for month in range(1, 13):
        path = meteorology_files[month]
        # print(f"读取CAMS气象 {year}-{month:02d}：t2m、u10、v10")
        meteorology_frames.append(
            _read_meteorology_month(
                path,
                year,
                month,
                admin_boundary
            )
        )

    meteorology = pd.concat(meteorology_frames, ignore_index=True)
    meteorology = meteorology.sort_values("datetime").reset_index(drop=True)

    if meteorology["datetime"].duplicated().any():
        raise ValueError("CAMS全年气象数据存在重复时间。")
    if len(meteorology) != expected:
        raise ValueError(
            f"CAMS气象年度小时数应为{expected}，实际为{len(meteorology)}。"
        )

    # 与辐射数据按北京时间逐小时精确匹配，不改变辐射时间处理方式。
    hourly = hourly.merge(
        meteorology,
        on="datetime",
        how="left",
        validate="one_to_one"
    )
    if hourly[["hourly_ambient_temperature", "hourly_wind_speed"]].isna().any().any():
        missing_count = int(
            hourly[["hourly_ambient_temperature", "hourly_wind_speed"]]
            .isna().any(axis=1).sum()
        )
        raise ValueError(
            f"CAMS辐射与气象数据时间匹配后缺失{missing_count}小时，"
            "请检查UTC/北京时间转换和时间覆盖。"
        )
    # ==================== 新增气象数据读取结束 ====================

    hourly["year"] = hourly["datetime"].dt.year
    hourly["month"] = hourly["datetime"].dt.month
    hourly["day"] = hourly["datetime"].dt.day
    hourly["hour"] = hourly["datetime"].dt.hour
    location_info.update({
        "city": region,
        "source": "CAMS",
        "year": year,
        "timezone": "Asia/Shanghai",
    })
    print(
        f"CAMS读取完成：{len(hourly)}小时（辐射＋气温＋风速）；代表性位置 "
        f"{location_info['latitude']:.4f}°N, {location_info['longitude']:.4f}°E"
    )
    if return_15min:
        return hourly, location_info, radiation_15min
    return hourly, location_info

