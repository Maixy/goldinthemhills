"""How far each reach is from the nearest road and trail (straight-line, approximate)."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd

from gold.config import CRS_METRIC
from gold.pipeline.build import load

MAX_SEARCH_M = 15_000


def access(f: gpd.GeoDataFrame) -> pd.DataFrame:
    mids = gpd.GeoDataFrame(geometry=f.geometry.interpolate(0.5, normalized=True), crs=CRS_METRIC)
    roads = load("roads")
    out = {}
    for kind in ["road", "trail"]:
        layer = roads[roads.kind == kind][["highway", "geometry"]]
        j = gpd.sjoin_nearest(mids, layer, how="left", max_distance=MAX_SEARCH_M, distance_col="d")
        j = j[~j.index.duplicated()]
        out[f"{kind}_km"] = (j.d / 1000).round(2).reindex(mids.index)
        if kind == "road":
            out["road_type"] = j.highway.reindex(mids.index).fillna("")
    df = pd.DataFrame(out, index=f.index)
    df["road_km"] = df.road_km.fillna(MAX_SEARCH_M / 1000)
    df["trail_km"] = df.trail_km.fillna(np.nan)
    return df
