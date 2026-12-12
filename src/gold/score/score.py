"""Combine per-reach evidence into a 0–100 score, keeping every component visible.

Weights are hand-set starting values from placer geology (gold comes from upstream
sources; it settles where the stream loses energy). `gold validate` checks them against
known placers held out of the evidence.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class Weights:
    gold_upstream: float = 0.36  # lode mines, placers, pathfinder metals and claims upstream
    placer_near: float = 0.22  # a documented placer on or just above this stretch
    district: float = 0.10  # inside or draining a historic mining district
    geology: float = 0.15  # gold-hosting rock upstream
    trap: float = 0.14  # stream shape that drops gold: gradient breaks, confluences
    name: float = 0.03  # "Gold Creek" and friends


W = Weights()


def _sat(x: np.ndarray, k: float) -> np.ndarray:
    """Saturating 0–1 transform: diminishing returns past k."""
    return 1.0 - np.exp(-np.clip(x, 0, None) / k)


def components(f: pd.DataFrame) -> pd.DataFrame:
    gold_up = _sat(f.lode_up + 1.5 * f.placer_up + f.metal_up + f.claims_up, 2.5)
    placer_near = _sat(f.placer_near, 1.0)
    district = np.where(f.district != "", 1.0, 0.7 * np.clip(f.district_up_km / 5.0, 0, 1))
    geology = np.clip(f.geo_up / 1.2, 0, 1) * 0.85 + 0.15 * _sat(f.fault_up_km, 3.0)

    br = np.nan_to_num(f.break_ratio.to_numpy(), nan=1.0)
    gradient_break = np.clip((br - 1.0) / 3.0, 0, 1)
    confluence = (f.inflows >= 2).astype(float)
    s = np.nan_to_num(f.slope.to_numpy(), nan=0.01)
    workable_gradient = np.where((s >= 0.002) & (s <= 0.04), 1.0, np.where(s < 0.002, 0.4, 0.6))
    trap = 0.45 * gradient_break + 0.25 * confluence + 0.30 * workable_gradient

    name = f.name_hint.astype(float)

    # Can you actually pan it? Mean annual flow in cfs; very large rivers only expose
    # bars at low water, and tiny trickles carry little gravel.
    q = np.nan_to_num(f.flow_cfs.to_numpy(), nan=5.0)
    pannable = np.select([q < 0.5, q < 2000, q < 6000], [0.45, 1.0, 0.8], 0.55)
    pannable = pannable * np.where(s > 0.15, 0.5, 1.0)

    # Glacial lowland gravel: thin "flour gold" at best unless a real source is upstream.
    glacial_penalty = np.where((f.lith_class == "glacial") & (gold_up < 0.25), 0.7, 1.0)

    return pd.DataFrame(
        {
            "c_gold_upstream": gold_up,
            "c_placer_near": placer_near,
            "c_district": district,
            "c_geology": geology,
            "c_trap": trap,
            "c_name": name,
            "m_pannable": pannable,
            "m_glacial": glacial_penalty,
        },
        index=f.index,
    )


def score(f: pd.DataFrame, w: Weights = W) -> pd.DataFrame:
    c = components(f)
    raw = (
        w.gold_upstream * c.c_gold_upstream
        + w.placer_near * c.c_placer_near
        + w.district * c.c_district
        + w.geology * c.c_geology
        + w.trap * c.c_trap
        + w.name * c.c_name
    )
    c["score"] = (100 * raw * c.m_pannable * c.m_glacial).round(1)
    return c


def weights_dict(w: Weights = W) -> dict:
    return asdict(w)
