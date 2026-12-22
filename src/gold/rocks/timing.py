"""When to go: a 7-day calendar per beach from daylight low tides and recent or forecast storms.

Sources (no keys):
  NOAA CO-OPS tide predictions     high/low times and heights (ft above MLLW) per station
  NOAA NDBC realtime observations  wave height and wind at buoys and coastal stations (last ~45 days)
  NWS gridpoint forecast           wave height and wind gusts for the coming week

A good agate day: a low tide in daylight (the lower the better), a storm in the last few days to
strip sand and expose fresh gravel, and the winter season (Nov-Mar), when storms keep doing that.
"""

from __future__ import annotations

import math
import time
from datetime import date, datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

import requests

from gold.fetch import SESSION

TZ = ZoneInfo("America/Los_Angeles")
UTC = ZoneInfo("UTC")
COOPS = "https://api.tidesandcurrents.noaa.gov/api/prod/datagetter"
NDBC = "https://www.ndbc.noaa.gov/data/realtime2/{id}.txt"
NWS = "https://api.weather.gov"
NWS_HEADERS = {"User-Agent": "goldinthemhills (personal research tool)", "Accept": "application/geo+json"}
SEASON_MONTHS = {11, 12, 1, 2, 3}
STORM_LOOKBACK_DAYS = 3


def _get(url: str, **kw) -> requests.Response | None:
    for attempt in range(4):
        try:
            r = SESSION.get(url, timeout=60, **kw)
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(3 * (attempt + 1)); continue
            return r
        except requests.RequestException:
            time.sleep(3 * (attempt + 1))
    return None


# --- daylight ------------------------------------------------------------------------------------

def sun_times(d: date, lat: float, lon: float) -> tuple[datetime, datetime]:
    """Sunrise and sunset (local time) from the standard sunrise equation; good to a couple of minutes."""
    j_star = (d - date(2000, 1, 1)).days - lon / 360  # mean solar noon, days since J2000 (lon east +)
    m = math.radians((357.5291 + 0.98560028 * j_star) % 360)
    c = 1.9148 * math.sin(m) + 0.02 * math.sin(2 * m) + 0.0003 * math.sin(3 * m)
    lam = math.radians((math.degrees(m) + c + 180 + 102.9372) % 360)
    transit = 2451545.0 + j_star + 0.0053 * math.sin(m) - 0.0069 * math.sin(2 * lam)
    dec = math.asin(math.sin(lam) * math.sin(math.radians(23.4397)))
    phi = math.radians(lat)
    cos_w = (math.sin(math.radians(-0.833)) - math.sin(phi) * math.sin(dec)) / (math.cos(phi) * math.cos(dec))
    w = math.degrees(math.acos(max(-1, min(1, cos_w))))

    def jd_to_local(jd: float) -> datetime:
        return (datetime(2000, 1, 1, 12, tzinfo=UTC) + timedelta(days=jd - 2451545.0)).astimezone(TZ)
    return jd_to_local(transit - w / 360), jd_to_local(transit + w / 360)


# --- tides ---------------------------------------------------------------------------------------

@lru_cache(maxsize=256)
def tides(station: str, start: date, days: int = 8) -> list[tuple[datetime, float, str]]:
    r = _get(COOPS, params={"product": "predictions", "station": station, "begin_date": start.strftime("%Y%m%d"),
                            "range": days * 24, "datum": "MLLW", "interval": "hilo", "units": "english",
                            "time_zone": "lst_ldt", "format": "json", "application": "goldinthemhills"})
    if r is None or r.status_code != 200:
        return []
    out = []
    for p in r.json().get("predictions", []):
        t = datetime.strptime(p["t"], "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
        out.append((t, float(p["v"]), p["type"]))
    return out


# --- storms --------------------------------------------------------------------------------------

@lru_cache(maxsize=128)
def buoy_obs(buoy: str) -> list[tuple[datetime, float | None, float | None]]:
    """(time, significant wave height m, gust m/s) for the last ~45 days."""
    r = _get(NDBC.format(id=buoy))
    if r is None or r.status_code != 200:
        return []
    out = []
    for line in r.text.splitlines():
        if line.startswith("#"):
            continue
        f = line.split()
        if len(f) < 9:
            continue
        try:
            t = datetime(int(f[0]), int(f[1]), int(f[2]), int(f[3]), int(f[4]), tzinfo=UTC).astimezone(TZ)
        except ValueError:
            continue
        num = lambda v: None if v == "MM" else float(v)
        out.append((t, num(f[8]), num(f[7])))
    return out


@lru_cache(maxsize=512)
def nws_forecast(lat: float, lon: float) -> dict[str, list[tuple[datetime, float]]]:
    """Hourly-ish wave height (m) and wind gust (m/s) for the coming week at a point."""
    r = _get(f"{NWS}/points/{lat:.4f},{lon:.4f}", headers=NWS_HEADERS)
    if r is None or r.status_code != 200:
        return {}
    grid = r.json()["properties"].get("forecastGridData")
    if not grid:
        return {}
    g = _get(grid, headers=NWS_HEADERS)
    if g is None or g.status_code != 200:
        return {}
    props = g.json()["properties"]

    def series(key: str, factor: float) -> list[tuple[datetime, float]]:
        out = []
        for v in (props.get(key) or {}).get("values", []):
            if v.get("value") is None:
                continue
            t = datetime.fromisoformat(v["validTime"].split("/")[0]).astimezone(TZ)
            out.append((t, float(v["value"]) * factor))
        return out
    return {"wave_m": series("waveHeight", 1.0), "gust_ms": series("windGust", 1 / 3.6)}  # km/h -> m/s


def storm_threshold(outer_coast: bool, exposure_code: str) -> tuple[float, float]:
    """(wave height m, gust m/s) that count as a beach-changing storm here."""
    if outer_coast:
        return 4.0, 25.0
    if exposure_code in ("E", "SE", "VE"):
        return 2.0, 20.0
    return 1.5, 17.0  # sheltered Puget Sound shores: only strong wind builds waves big enough


def daily_storms(buoy: str, lat: float, lon: float, start: date, days: int) -> dict[date, dict]:
    """Per day: max wave height and gust. Observed at the buoy up to today; NWS forecast from today on."""
    out: dict[date, dict] = {}
    today = date.today()

    def bump(d: date, key: str, v: float, source: str):
        x = out.setdefault(d, {"wave_m": None, "gust_ms": None, "source": source})
        if x[key] is None or v > x[key]:
            x[key] = v
            x["source"] = source
    lo = start - timedelta(days=STORM_LOOKBACK_DAYS + 1)
    for t, wv, gst in (buoy_obs(buoy) if buoy else []):
        d = t.date()
        if lo <= d <= today:
            if wv is not None:
                bump(d, "wave_m", wv, f"buoy {buoy}")
            if gst is not None:
                bump(d, "gust_ms", gst, f"buoy {buoy}")
    fc = nws_forecast(round(lat, 3), round(lon, 3))
    for key in ("wave_m", "gust_ms"):
        for t, v in fc.get(key, []):
            if today <= t.date() <= start + timedelta(days=days):
                bump(t.date(), key, v, "forecast")
    return out


# --- calendar ------------------------------------------------------------------------------------

def _tide_quality(ft: float, tide_range: float) -> float:
    """How low a low tide is for this station: at or below MLLW is great; otherwise judged against
    the station's tidal range (Puget Sound swings ~12 ft, the outer coast ~8 ft)."""
    if ft <= 0:
        return 1.0
    frac = ft / max(tide_range, 4.0)
    return 0.7 if frac <= 0.15 else 0.4 if frac <= 0.3 else 0.0


def calendar(beach: dict, start: date | None = None, days: int = 7) -> dict:
    """7 go-day ratings for one beach. beach needs lat, lon, tide_station, buoy, outer_coast, exposure_code."""
    start = start or date.today()
    lat, lon = beach["lat"], beach["lon"]
    preds = tides(beach["tide_station"], start, days + 1) if beach.get("tide_station") else []
    storms = daily_storms(beach.get("buoy", ""), lat, lon, start, days)
    wave_t, gust_t = storm_threshold(beach.get("outer_coast", False), beach.get("exposure_code", ""))
    heights = [v for _, v, _ in preds]
    tide_range = (max(heights) - min(heights)) if heights else 8.0

    def is_storm(d: date) -> tuple[bool, str]:
        x = storms.get(d)
        if not x:
            return False, ""
        if x["wave_m"] is not None and x["wave_m"] >= wave_t:
            return True, f"{x['wave_m']:.1f} m waves ({x['source']})"
        if x["gust_ms"] is not None and x["gust_ms"] >= gust_t:
            return True, f"gusts to {x['gust_ms'] * 2.237:.0f} mph ({x['source']})"
        return False, ""

    out = []
    for k in range(days):
        d = start + timedelta(days=k)
        rise, sset = sun_times(d, lat, lon)
        lows = [(t, v) for t, v, typ in preds if typ == "L" and t.date() == d]
        best = None
        for t, v in lows:
            # Walk out on the falling tide: want ~2 h before low through 1 h after, mostly in daylight.
            a, b = max(t - timedelta(hours=2), rise), min(t + timedelta(hours=1), sset)
            if (b - a) >= timedelta(minutes=90) and (best is None or v < best[1]):
                best = (t, v, a, b)
        storm_note = ""
        recent = False
        for back in range(0, STORM_LOOKBACK_DAYS + 1):
            hit, note = is_storm(d - timedelta(days=back))
            if hit:
                recent, storm_note = True, f"{note}, {(d - timedelta(days=back)).strftime('%a %b %-d')}"
                break
        season = d.month in SEASON_MONTHS
        q = _tide_quality(best[1], tide_range) if best else 0.0
        if q >= 0.7 and recent and season:
            rating = "great"
        elif (q >= 0.7 and (recent or season)) or (q >= 0.4 and recent):
            rating = "good"
        elif q >= 0.4:
            rating = "fair"
        else:
            rating = "poor"
        out.append({
            "date": d.isoformat(), "rating": rating, "in_season": season,
            "low_time": best[0].strftime("%-I:%M %p") if best else None,
            "low_ft": round(best[1], 1) if best else None,
            "walk_window": f"{best[2].strftime('%-I:%M')}–{best[3].strftime('%-I:%M %p')}" if best else None,
            "sunrise": rise.strftime("%-I:%M %p"), "sunset": sset.strftime("%-I:%M %p"),
            "storm": storm_note or None,
            "no_daylight_low": best is None and bool(lows),
        })
    return {"days": out, "tide_station": beach.get("tide_station"), "buoy": beach.get("buoy") or None,
            "storm_threshold": {"wave_m": wave_t, "gust_mph": round(gust_t * 2.237)}}
