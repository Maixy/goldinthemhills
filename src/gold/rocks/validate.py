"""Sanity check for the beach-agate score (there is no public dataset of agate finds to hold out).

Beaches that guidebooks and agency pages commonly name for agates should rank high on the
evidence, whatever their legal status. Prints each one's best nearby shore unit and percentile.
"""

from __future__ import annotations

import geopandas as gpd

from gold.pipeline.build import load

NAMED = {
    "Moclips": (47.245, -124.215), "Pacific Beach": (47.205, -124.205), "Damon Point": (46.94, -124.11),
    "Westport": (46.89, -124.12), "Ocean Park": (46.49, -124.058), "Long Beach": (46.35, -124.06),
    "Crescent Beach (Joyce)": (48.163, -123.73), "Dungeness": (48.17, -123.17),
    "Port Angeles cliffs": (48.125, -123.33), "Maxwelton (Whidbey)": (47.94, -122.44),
    "Ruby Beach (park)": (47.71, -124.416), "Kalaloch (park)": (47.61, -124.375), "Rialto (park)": (47.92, -124.64),
}
BAR = 80.0


def named_beaches() -> None:
    s = load("shore")
    beach = ~s.beach_type.isin({"Mud flat", "Estuary wetland", "Channel", "Man-made"})
    s = s[beach].copy()
    s["pct"] = s.score.rank(pct=True) * 100
    pts = gpd.GeoSeries(gpd.points_from_xy([v[1] for v in NAMED.values()], [v[0] for v in NAMED.values()]),
                        crs=4326).to_crs(s.crs)
    hits = 0
    for (name, _), p in zip(NAMED.items(), pts):
        near = s[s.distance(p) < 1500]
        if near.empty:
            print(f"{name:24} no shore unit within 1.5 km")
            continue
        b = near.sort_values("score", ascending=False).iloc[0]
        hits += b.pct >= BAR
        print(f"{name:24} {b.pct:5.1f}th pct  score {b.score:5.1f}  {b.beach_type:<32} {b.legal_status:<8} {b.legal_reason[:60]}")
    print(f"\n{hits}/{len(NAMED)} named beaches in the top {100 - BAR:.0f}% of western WA beach units")
