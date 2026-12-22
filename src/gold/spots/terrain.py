"""Find where to dig on a stretch from 1 m lidar terrain (USGS 3DEP).

For each stretch: download the bare-earth DEM around it, trace the channel bottom, compute height
above the channel (a "relative elevation model"), and look for the places gold settles:

  bar         low, flat gravel just above the water, best on the inside of a bend
  gradient    where a steep run flattens out (the current slows and drops heavy material)
  narrows     the valley pinches between steep banks: likely bedrock with cracks and riffles
  bench       a flat shelf several metres above today's channel: old high-water gravel
  confluence  just below where a tributary comes in

Each spot carries the numbers behind it. Also writes a shaded-relief PNG tinted by height above
the channel, so the viewer can show the bars and benches on the map.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

import numpy as np
import rasterio
import requests
from PIL import Image
from pyproj import Transformer
from rasterio.transform import rowcol
from scipy import ndimage
from scipy.spatial import cKDTree
from shapely import LineString, MultiLineString, Point
from shapely.ops import linemerge

from gold.config import CRS_LATLON, CRS_METRIC, RAW
from gold.fetch import SESSION

SERVICE = "https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer"
CACHE = RAW / "dem"
TO_LL = Transformer.from_crs(CRS_METRIC, CRS_LATLON, always_xy=True)
PAD_M = 300
MAX_PX = 4000


@dataclass
class Spot:
    kind: str
    x: float
    y: float
    along_m: float  # metres downstream from the top of the stretch
    strength: float
    facts: dict = field(default_factory=dict)


# --- data ------------------------------------------------------------------------------------

def lidar_source(x: float, y: float) -> dict:
    """Finest 3DEP source under a point: project name and pixel size."""
    try:
        r = SESSION.get(f"{SERVICE}/query", params={
            "geometry": f"{x},{y}", "geometryType": "esriGeometryPoint", "inSR": 32610,
            "spatialRel": "esriSpatialRelIntersects", "outFields": "Name,LowPS,Category",
            "returnGeometry": "false", "f": "json"}, timeout=60)
        feats = [f["attributes"] for f in r.json().get("features", []) if f["attributes"].get("Category") == 1]
    except Exception:
        return {"name": None, "pixel_m": None}
    if not feats:
        return {"name": None, "pixel_m": None}
    best = min(feats, key=lambda a: a["LowPS"])
    return {"name": best["Name"], "pixel_m": round(float(best["LowPS"]), 1)}


def fetch_dem(key: str, bounds: tuple[float, float, float, float]):
    """Bare-earth DEM for bounds (UTM 10N), ~1 m pixels, cached on disk."""
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{key}.tif"
    if not path.exists():
        x0, y0, x1, y1 = bounds
        res = max(1.0, max(x1 - x0, y1 - y0) / MAX_PX)
        w, h = int(math.ceil((x1 - x0) / res)), int(math.ceil((y1 - y0) / res))
        params = {
            "bbox": f"{x0},{y0},{x1},{y1}", "bboxSR": 32610, "imageSR": 32610, "size": f"{w},{h}",
            "format": "tiff", "pixelType": "F32", "noDataInterpretation": "esriNoDataMatchAny",
            "interpolation": "RSP_BilinearInterpolation", "f": "image"}
        for attempt in range(6):  # the service drops connections under load; back off and retry
            try:
                r = SESSION.post(f"{SERVICE}/exportImage", data=params, timeout=300)
                if r.status_code < 500:
                    break
            except requests.RequestException:
                if attempt == 5:
                    raise
            time.sleep(5 * 2 ** attempt)
        r.raise_for_status()
        if not r.headers.get("content-type", "").startswith("image"):
            raise RuntimeError(f"3DEP returned {r.headers.get('content-type')}: {r.text[:200]}")
        tmp = path.with_suffix(".part")
        tmp.write_bytes(r.content)
        tmp.rename(path)
    with rasterio.open(path) as src:
        z = src.read(1).astype("float32")
        if src.nodata is not None:
            z[z == src.nodata] = np.nan
        z[(z < -100) | (z > 5000)] = np.nan
        return z, src.transform


# --- geometry helpers ------------------------------------------------------------------------

def _line(geom) -> LineString:
    if isinstance(geom, MultiLineString):
        m = linemerge(geom)
        geom = m if isinstance(m, LineString) else max(m.geoms, key=lambda g: g.length)
    return geom


def _stations(line: LineString, step: float) -> np.ndarray:
    n = max(2, int(line.length // step) + 1)
    d = np.linspace(0, line.length, n)
    return np.array([line.interpolate(t).coords[0] for t in d]), d


def _sample(z, transform, xy: np.ndarray) -> np.ndarray:
    r, c = rowcol(transform, xy[:, 0], xy[:, 1])
    r, c = np.asarray(r), np.asarray(c)
    ok = (r >= 0) & (r < z.shape[0]) & (c >= 0) & (c < z.shape[1])
    out = np.full(len(xy), np.nan, dtype="float32")
    out[ok] = z[r[ok], c[ok]]
    return out


# --- analysis --------------------------------------------------------------------------------

def analyse(key: str, geom, flow_cfs: float, junctions: list[tuple[str, float, float]],
            png_path=None) -> dict:
    """Spots for one stretch. geom in UTM 10N, flowing in its digitised direction (downstream)."""
    line = _line(geom)
    x0, y0, x1, y1 = line.bounds
    bounds = (x0 - PAD_M, y0 - PAD_M, x1 + PAD_M, y1 + PAD_M)
    z, T = fetch_dem(key, bounds)
    px = abs(T.a)
    if np.isnan(z).mean() > 0.5:
        return {"spots": [], "note": "no elevation data here"}

    # 1. Channel bottom: lowest ground near each station along the mapped line.
    xy, along = _stations(line, 5.0)
    zs = _sample(z, T, xy)
    if np.nanmean(zs[: len(zs) // 4 + 1]) < np.nanmean(zs[-(len(zs) // 4 + 1):]):
        line = LineString(line.coords[::-1])
        xy, along = _stations(line, 5.0)
    search = float(np.clip(3 * math.sqrt(max(flow_cfs or 1, 1)), 8, 40))
    rr = int(search / px)
    rows, cols = np.indices(z.shape)
    chan = []
    for (x, y) in xy:
        r, c = rowcol(T, x, y)
        r0, r1, c0, c1 = max(r - rr, 0), min(r + rr + 1, z.shape[0]), max(c - rr, 0), min(c + rr + 1, z.shape[1])
        win = z[r0:r1, c0:c1]
        if win.size == 0 or np.all(np.isnan(win)):
            chan.append((x, y, np.nan)); continue
        k = np.nanargmin(win)
        wr, wc = np.unravel_index(k, win.shape)
        cx, cy = T * (c0 + wc + 0.5, r0 + wr + 0.5)
        chan.append((cx, cy, win[wr, wc]))
    chan = np.array(chan, dtype="float64")
    good = ~np.isnan(chan[:, 2])
    if good.sum() < 10:
        return {"spots": [], "note": "channel not found in the terrain"}
    chan, along = chan[good], along[good]
    # Smooth the traced path a little, then force the bed to run downhill.
    for k in (0, 1):
        chan[:, k] = ndimage.median_filter(chan[:, k], size=5, mode="nearest")
    chan[:, 2] = _decreasing(ndimage.median_filter(chan[:, 2], size=9, mode="nearest"))
    tree = cKDTree(chan[:, :2])

    # 2. Height above the channel and distance from it, for every pixel.
    cx, cy = T * (cols + 0.5, rows + 0.5)
    dist, idx = tree.query(np.column_stack([cx.ravel(), cy.ravel()]), k=1, workers=-1)
    dist = dist.reshape(z.shape)
    idx = idx.reshape(z.shape)
    rem = z - chan[idx, 2]
    # Pixels past either end of the stretch belong to other water; leave them out.
    n_st = len(chan)
    ends = np.zeros(z.shape, dtype=bool)
    for k0, k1, sgn in ((0, min(3, n_st - 1), -1), (n_st - 1, max(n_st - 4, 0), 1)):
        ux, uy = chan[k0, 0] - chan[k1, 0], chan[k0, 1] - chan[k1, 1]
        norm = math.hypot(ux, uy) or 1
        ahead = ((cx - chan[k0, 0]) * ux + (cy - chan[k0, 1]) * uy) / norm
        ends |= (idx == k0) & (ahead > 0)
    rem = np.where(ends, np.nan, rem)
    dist = np.where(ends, np.inf, dist)
    gy, gx = np.gradient(z, px)
    slope = np.degrees(np.arctan(np.hypot(gx, gy)))
    half_w = float(np.clip(1.2 * math.sqrt(max(flow_cfs or 1, 1)), 3, 60))  # rough wetted half-width

    # 3. Bends: heading change over ±25 m along the channel; side of each pixel.
    n = len(chan)
    step = 5
    w = max(1, 25 // step)
    hd = np.unwrap(np.arctan2(np.gradient(chan[:, 1]), np.gradient(chan[:, 0])))
    curv = np.zeros(n)
    for k in range(n):
        a, b = max(k - w, 0), min(k + w, n - 1)
        if b > a:
            curv[k] = (hd[b] - hd[a]) / ((b - a) * step)  # rad per metre; >0 = turning left
    dxc, dyc = np.gradient(chan[:, 0]), np.gradient(chan[:, 1])
    side = np.sign(dxc[idx] * (cy - chan[idx, 1]) - dyc[idx] * (cx - chan[idx, 0]))  # +1 = left bank

    # 4. Profile slope and gradient breaks.
    def bed_slope(k0, k1):
        if k1 <= k0:
            return np.nan
        return (chan[k0, 2] - chan[k1, 2]) / max(along[k1] - along[k0], 1)
    win_n = max(3, int(60 / step))
    spots: list[Spot] = []
    breaks = []
    for k in range(win_n, n - win_n):
        up, dn = bed_slope(k - win_n, k), bed_slope(k, k + win_n)
        if up == up and dn == dn and up >= 0.02 and up >= 2.5 * max(dn, 0.002):
            breaks.append((k, up, dn))
    for k, up, dn in _nms(breaks, along, 120, key=lambda b: b[1] / max(b[2], 0.002)):
        spots.append(Spot("gradient", chan[k, 0], chan[k, 1], along[k], min(up / max(dn, 0.002), 10) / 10,
                          {"slope_above_pct": round(up * 100, 1), "slope_below_pct": round(max(dn, 0) * 100, 1)}))

    near = dist <= half_w + 60
    # 5. Bars: low, gentle ground beside the water.
    bar_mask = near & (rem > 0.15) & (rem < 1.6) & (slope < 10) & (dist > half_w * 0.3)
    min_bar = max(40.0, 6 * half_w) / (px * px)
    for rs, cs, area_px in _blobs(bar_mask, min_bar):
        wet = dist[rs, cs] <= half_w + 15
        pick_i = np.argmin(np.where(wet, idx[rs, cs], 10 ** 9)) if wet.any() else np.argmin(idx[rs, cs])
        r, c = int(rs[pick_i]), int(cs[pick_i])  # head of the bar, at the water's edge
        k = idx[r, c]
        k_mid = int(np.median(idx[rs, cs]))
        s_side = np.sign(np.sum(side[rs, cs]))
        inside = curv[k_mid] * s_side > 0.004  # the bar sits on the side the channel turns toward
        after_break = any(0 < along[k] - along[b[0]] < 150 for b in breaks)
        x, y = T * (c + 0.5, r + 0.5)
        strength = math.sqrt(area_px * px * px) / 40 * (1.6 if inside else 1) * (1.3 if after_break else 1)
        spots.append(Spot("bar", x, y, along[k], strength, {
            "area_m2": int(area_px * px * px), "height_above_water_m": round(float(np.nanmedian(rem[rs, cs])), 1),
            "inside_of_bend": bool(inside), "below_gradient_break": bool(after_break)}))

    # 6. Narrows: valley floor width (ground < 2.5 m above the bed) along the channel.
    floor = (rem < 2.5) & (dist < 150)
    width = np.bincount(idx[floor], minlength=n) * px * px / step  # m² per 5 m station ≈ width
    width = ndimage.uniform_filter1d(width.astype(float), 9, mode="nearest")
    med = float(np.median(width[width > 0])) if (width > 0).any() else 0
    bank = (dist > half_w) & (dist < half_w + 25)
    bank_slope = np.bincount(idx[bank], weights=np.nan_to_num(slope[bank]), minlength=n) / np.maximum(
        np.bincount(idx[bank], minlength=n), 1)
    cands = [(k, width[k], bank_slope[k]) for k in range(w, n - w)
             if med and width[k] < 0.55 * med and bank_slope[k] > 28]
    for k, wd, bs in _nms(cands, along, 200, key=lambda c: -c[1]):
        kk = min(k + 6, n - 1)  # just below the pinch, where the current releases
        spots.append(Spot("narrows", chan[kk, 0], chan[kk, 1], along[kk], min(med / max(wd, 1), 6) / 6,
                          {"valley_floor_width_m": int(wd), "typical_width_m": int(med),
                           "bank_slope_deg": int(bs)}))

    # 7. Benches: flat shelves 3-20 m above the bed, not far from it.
    bench_mask = (dist > half_w + 10) & (dist < 250) & (rem > 3) & (rem < 20) & (slope < 7)
    for rs, cs, area_px in _blobs(bench_mask, 1200 / (px * px)):
        pick_i = int(np.argmin(dist[rs, cs]))
        r, c = int(rs[pick_i]), int(cs[pick_i])  # the edge nearest the water, where a cut bank shows the gravel
        k = idx[r, c]
        x, y = T * (c + 0.5, r + 0.5)
        h = float(np.nanmedian(rem[rs, cs]))
        spots.append(Spot("bench", x, y, along[k], min(area_px * px * px / 8000, 1.5) * (1.2 if h < 10 else 0.8), {
            "area_m2": int(area_px * px * px), "height_above_water_m": round(h, 1),
            "distance_from_water_m": int(dist[r, c])}))

    # 8. Confluences from the stream network.
    for name, jx, jy in junctions:
        d, k = tree.query((jx, jy))
        if d > 80:
            continue
        kk = min(k + 4, n - 1)
        spots.append(Spot("confluence", chan[kk, 0], chan[kk, 1], along[kk], 0.6,
                          {"tributary": name or "a side creek"}))

    picked = _pick(spots)
    out = {"spots": [_spot_json(s, k) for k, s in enumerate(picked)],
           "profile": {"length_m": int(along[-1]), "drop_m": round(float(chan[0, 2] - chan[-1, 2]), 1),
                       "typical_valley_floor_width_m": int(med) if med else None},
           "pixel_m": round(px, 2)}
    if png_path is not None:
        out["overlay"] = _overlay(z, rem, dist, T, png_path)
    return out


def _decreasing(y: np.ndarray) -> np.ndarray:
    """Closest non-increasing sequence (pool-adjacent-violators): a bed that only runs downhill,
    without letting one deep pit drag everything below it down."""
    vals, wts, lens = [], [], []
    for v in y.astype(float):
        vals.append(v); wts.append(1.0); lens.append(1)
        while len(vals) > 1 and vals[-2] < vals[-1]:
            v2, w2, l2 = vals.pop(), wts.pop(), lens.pop()
            v1, w1, l1 = vals.pop(), wts.pop(), lens.pop()
            vals.append((v1 * w1 + v2 * w2) / (w1 + w2)); wts.append(w1 + w2); lens.append(l1 + l2)
    return np.repeat(vals, lens)


def _nms(items, along, sep, key):
    """Keep the strongest items at least `sep` metres apart."""
    keep = []
    for it in sorted(items, key=key, reverse=True):
        if all(abs(along[it[0]] - along[j[0]]) >= sep for j in keep):
            keep.append(it)
    return keep


def _blobs(mask, min_px):
    """Connected patches at least min_px in size, largest first, as (rows, cols, size)."""
    lab, n = ndimage.label(mask)
    if n == 0:
        return []
    sizes = ndimage.sum(mask, lab, index=np.arange(1, n + 1))
    boxes = ndimage.find_objects(lab)
    out = []
    for k in np.argsort(sizes)[::-1][:40]:
        if sizes[k] < min_px:
            break
        sl = boxes[k]
        rs, cs = np.nonzero(lab[sl] == (k + 1))
        out.append((rs + sl[0].start, cs + sl[1].start, float(sizes[k])))
    return out


PRIORITY = {"bar": 1.0, "gradient": 0.9, "narrows": 0.8, "confluence": 0.6, "bench": 0.55}
PER_KIND = {"bar": 3, "gradient": 2, "narrows": 2, "confluence": 1, "bench": 2}


def _pick(spots: list[Spot], n: int = 6) -> list[Spot]:
    chosen: list[Spot] = []
    count: dict[str, int] = {}
    for s in sorted(spots, key=lambda s: PRIORITY[s.kind] * (0.5 + s.strength), reverse=True):
        if count.get(s.kind, 0) >= PER_KIND[s.kind]:
            continue
        if any(math.hypot(s.x - c.x, s.y - c.y) < 70 for c in chosen):
            continue
        chosen.append(s)
        count[s.kind] = count.get(s.kind, 0) + 1
        if len(chosen) >= n:
            break
    chosen.sort(key=lambda s: s.along_m)
    return chosen


WHAT = {
    "bar": "Gravel bar just above the water",
    "gradient": "Where a steeper run flattens out",
    "narrows": "Just below a narrow, steep-banked pinch (likely bedrock)",
    "bench": "Flat shelf above the creek (possible old high-water gravel)",
    "confluence": "Just below a side creek joins",
}


def _spot_json(s: Spot, k: int) -> dict:
    lon, lat = TO_LL.transform(s.x, s.y)
    facts = {k2: (float(v) if isinstance(v, np.floating) else int(v) if isinstance(v, np.integer) else
                  bool(v) if isinstance(v, np.bool_) else v) for k2, v in s.facts.items()}
    return {"label": "ABCDEFGH"[k], "kind": s.kind, "what": WHAT[s.kind], "lon": round(lon, 6),
            "lat": round(lat, 6), "m_from_top": int(s.along_m), "strength": round(float(s.strength), 2), **facts}


def _overlay(z, rem, dist, T, png_path) -> dict:
    """Shaded relief tinted by height above the channel; transparent away from the stream."""
    zz = np.where(np.isnan(z), np.nanmin(z), z)
    px = abs(T.a)
    gy, gx = np.gradient(zz, px)
    az, alt = math.radians(315), math.radians(45)
    sl = np.arctan(np.hypot(gx, gy))
    asp = np.arctan2(-gx, gy)
    shade = np.clip(np.sin(alt) * np.cos(sl) + np.cos(alt) * np.sin(sl) * np.cos(az - asp), 0, 1)
    base = (60 + 180 * shade)[..., None] * np.ones(3)
    # Tint: water level blue → bar-height gold → bench-height tan, fading out by 20 m.
    stops = [(0.0, (70, 130, 200)), (1.5, (235, 190, 60)), (6.0, (210, 150, 90)), (20.0, (200, 200, 200))]
    r = np.clip(np.nan_to_num(rem, nan=99), 0, 20)
    tint = np.zeros(z.shape + (3,))
    for (a, ca), (b, cb) in zip(stops, stops[1:]):
        m = (r >= a) & (r <= b)
        f = ((r - a) / (b - a))[m][:, None]
        tint[m] = np.array(ca) * (1 - f) + np.array(cb) * f
    strength = (np.clip(1 - r / 20, 0, 1) * (np.nan_to_num(rem, nan=-9) > -1))[..., None] * 0.65
    rgb = base * (1 - strength) + tint * strength
    alpha = np.clip((240 - dist) / 50, 0, 1) * 235
    img = np.dstack([rgb, alpha]).astype("uint8")
    im = Image.fromarray(img, "RGBA")
    if max(im.size) > 1600:
        k = 1600 / max(im.size)
        im = im.resize((int(im.width * k), int(im.height * k)), Image.Resampling.LANCZOS)
    png_path.parent.mkdir(parents=True, exist_ok=True)
    im.save(png_path, optimize=True)
    h, w = z.shape
    corners = [T * (0, 0), T * (w, 0), T * (w, h), T * (0, h)]
    return {"image": png_path.name, "coordinates": [[round(v, 6) for v in TO_LL.transform(x, y)]
                                                    for x, y in corners]}


def point_overlay(key: str, x: float, y: float, png_path, half_m: float = 800) -> dict | None:
    """Shaded relief around a point (UTM 10N), fading out from the centre: for mineral sites."""
    z, T = fetch_dem(f"pt-{key}", (x - half_m, y - half_m, x + half_m, y + half_m))
    if np.isnan(z).mean() > 0.5:
        return None
    rows, cols = np.indices(z.shape)
    cx, cy = T * (cols + 0.5, rows + 0.5)
    dist = np.hypot(cx - x, cy - y) - (half_m - 300)  # full strength within ~500 m, fading to the edge
    out = _overlay(z, np.full(z.shape, np.nan), dist, T, png_path)
    return out
