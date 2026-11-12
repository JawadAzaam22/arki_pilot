import math
from datetime import date


def extraterrestrial_radiation_mm(lat_deg: float, d: date) -> float:
    j = d.timetuple().tm_yday
    phi = math.radians(lat_deg)
    dr = 1 + 0.033 * math.cos(2 * math.pi * j / 365)
    delta = 0.409 * math.sin(2 * math.pi * j / 365 - 1.39)
    x = max(-1.0, min(1.0, -math.tan(phi) * math.tan(delta)))
    ws = math.acos(x)
    ra = (24 * 60 / math.pi) * 0.0820 * dr * (
        ws * math.sin(phi) * math.sin(delta) + math.cos(phi) * math.cos(delta) * math.sin(ws)
    )
    return ra * 0.408


def hargreaves_et0(tmax: float, tmin: float, lat_deg: float, d: date) -> float:
    tmean = (tmax + tmin) / 2
    rng = max(tmax - tmin, 0.0)
    return max(0.0, 0.0023 * (tmean + 17.8) * math.sqrt(rng) * extraterrestrial_radiation_mm(lat_deg, d))
