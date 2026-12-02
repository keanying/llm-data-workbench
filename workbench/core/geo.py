"""基础设施层 · 坐标工具：两点距离、GCJ02 → WGS84 换算（数据访问层写交付表、业务层比对都用）。"""
import math


def _num(v):
    try:
        f = float(v)
        return f if f == f else None
    except (TypeError, ValueError):
        return None


def distance_m(lat1, lng1, lat2, lng2):
    vals = [_num(x) for x in (lat1, lng1, lat2, lng2)]
    if any(v is None for v in vals):
        return None
    lat1, lng1, lat2, lng2 = map(math.radians, vals)
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 6371000 * 2 * math.asin(math.sqrt(h))


# ---------------------------------------------------------------- 坐标系
_A, _EE = 6378245.0, 0.00669342162296594323


def _tlat(x, y):
    r = -100 + 2 * x + 3 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
    r += (20 * math.sin(6 * x * math.pi) + 20 * math.sin(2 * x * math.pi)) * 2 / 3
    r += (20 * math.sin(y * math.pi) + 40 * math.sin(y / 3 * math.pi)) * 2 / 3
    r += (160 * math.sin(y / 12 * math.pi) + 320 * math.sin(y * math.pi / 30)) * 2 / 3
    return r


def _tlng(x, y):
    r = 300 + x + 2 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
    r += (20 * math.sin(6 * x * math.pi) + 20 * math.sin(2 * x * math.pi)) * 2 / 3
    r += (20 * math.sin(x * math.pi) + 40 * math.sin(x / 3 * math.pi)) * 2 / 3
    r += (150 * math.sin(x / 12 * math.pi) + 300 * math.sin(x / 30 * math.pi)) * 2 / 3
    return r


def gcj02_to_wgs84(lng, lat):
    """GCJ02（火星坐标，国内地图/携程/客户景区表）→ WGS84，精度约 1~2 米。境外坐标原样返回。"""
    lng, lat = _num(lng), _num(lat)
    if lng is None or lat is None:
        return lng, lat
    if not (72.004 <= lng <= 137.8347 and 0.8293 <= lat <= 55.8271):
        return lng, lat
    dlat, dlng = _tlat(lng - 105, lat - 35), _tlng(lng - 105, lat - 35)
    rl = lat / 180 * math.pi
    mg = 1 - _EE * math.sin(rl) ** 2
    sm = math.sqrt(mg)
    dlat = dlat * 180 / ((_A * (1 - _EE)) / (mg * sm) * math.pi)
    dlng = dlng * 180 / (_A / sm * math.cos(rl) * math.pi)
    return lng - dlng, lat - dlat
