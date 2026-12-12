"""HTTP helpers: plain file downloads and paged ArcGIS REST layer queries."""

from __future__ import annotations

import json
import time
from pathlib import Path

import requests

SESSION = requests.Session()
SESSION.headers["User-Agent"] = "goldinthemhills-pipeline/0.1"


def _get(url: str, **kw) -> requests.Response:
    for attempt in range(5):
        try:
            r = SESSION.get(url, timeout=120, **kw)
            if r.status_code < 500:
                r.raise_for_status()
                return r
        except requests.RequestException:
            if attempt == 4:
                raise
        time.sleep(2 ** attempt)
    r.raise_for_status()
    return r


def download(url: str, dest: Path, force: bool = False) -> Path:
    """Stream a file to disk. Skips the download when the file is already there."""
    if dest.exists() and not force:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with _get(url, stream=True) as r, open(tmp, "wb") as f:
        for chunk in r.iter_content(1 << 20):
            f.write(chunk)
    tmp.rename(dest)
    return dest


def arcgis_layer(
    layer_url: str,
    dest: Path,
    where: str = "1=1",
    bbox: tuple[float, float, float, float] | None = None,
    geometry: bool = True,
    chunk: int = 500,
    force: bool = False,
    simplify_deg: float | None = None,
) -> Path:
    """Fetch every feature of an ArcGIS MapServer/FeatureServer layer as GeoJSON (WGS84).

    Pages by object id, so it works whatever the server's record limit is.
    Tables (no geometry) are written as GeoJSON features with null geometry.
    """
    if dest.exists() and not force:
        return dest
    base = {"where": where, "f": "json"}
    if bbox:
        base.update(
            geometry=",".join(map(str, bbox)),
            geometryType="esriGeometryEnvelope",
            inSR="4326",
            spatialRel="esriSpatialRelIntersects",
        )
    ids = _get(f"{layer_url}/query", params={**base, "returnIdsOnly": "true"}).json()
    if "error" in ids:
        raise RuntimeError(f"{layer_url}: {ids['error']}")
    oids = sorted(ids.get("objectIds") or [])
    features: list[dict] = []
    for i in range(0, len(oids), chunk):
        part = oids[i : i + chunk]
        params = {
            "objectIds": ",".join(map(str, part)),
            "outFields": "*",
            "returnGeometry": "true" if geometry else "false",
            "outSR": "4326",
            "f": "geojson" if geometry else "json",
        }
        if simplify_deg:
            params["maxAllowableOffset"] = str(simplify_deg)
        r = SESSION.post(f"{layer_url}/query", data=params, timeout=300)
        r.raise_for_status()
        body = r.json()
        if "error" in body:
            raise RuntimeError(f"{layer_url}: {body['error']}")
        if geometry:
            features.extend(body["features"])
        else:
            features.extend(
                {"type": "Feature", "geometry": None, "properties": f["attributes"]}
                for f in body["features"]
            )
        print(f"  {dest.name}: {len(features)}/{len(oids)}", end="\r", flush=True)
    print()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps({"type": "FeatureCollection", "features": features}))
    return dest
