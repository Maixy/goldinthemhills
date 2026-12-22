"""Lidar dig spots for a run's stretches (main and also tiers)."""

from __future__ import annotations

import sys
import time
from concurrent.futures import ThreadPoolExecutor

from shapely import MultiLineString
from shapely.geometry import Point

from gold.spots import terrain

KIND_HINT = {
    "bar": "Dig at the upstream head of the bar and along its edge nearest the main current; go down to the "
           "coarse layer or to bedrock.",
    "gradient": "Heavy material drops where the current slows: try behind the first big boulders and in the "
                "first gravel below the steep run.",
    "narrows": "Check bedrock cracks, crevices and moss in and just below the pinch.",
    "bench": "Look for rounded river cobbles in the bank or tree roots; if present, test-pan the gravel just "
             "above the clay or bedrock.",
    "confluence": "Try the gravel on the inside where the two flows meet and just downstream.",
}


def _junctions(seq: list[int], reaches, graph) -> list[tuple[str, float, float]]:
    out = []
    on = set(seq)
    for j in seq:
        for c in graph.children.get(j, []):
            if c in on:
                continue
            g = reaches.geometry.iat[c]
            if g.geom_type == "MultiLineString":
                g = max(g.geoms, key=lambda x: x.length)
            x, y = g.coords[-1][:2]
            if graph.length[c] > 0.05:
                out.append((reaches.name.iat[c], x, y))
    return out


def add_spots(results: list[dict], reaches, graph, run_dir, tiers=("main", "also"), workers: int = 2,
              only_missing: bool = False, hints: dict | None = None) -> list[dict]:
    """Returns the results that gained spots."""
    todo = [r for r in results if r["tier"] in tiers and not (only_missing and r.get("terrain"))]
    t0 = time.time()

    def one(r):
        seq = r["reach_seq"]
        geoms = []
        for j in seq:
            g = reaches.geometry.iat[j]
            geoms += list(g.geoms) if g.geom_type == "MultiLineString" else [g]
        geom = MultiLineString(geoms)
        flow = float(reaches.flow_cfs.iat[r["reach_pos"]] or 1)
        try:
            out = terrain.analyse(r["id"], geom, flow, _junctions(seq, reaches, graph),
                                  png_path=run_dir / "terrain" / f"{r['id']}.png")
            c = geom.centroid
            out["lidar"] = terrain.lidar_source(c.x, c.y)
            return r, out, None
        except Exception as e:
            return r, None, e

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for r, out, err in pool.map(one, todo):
            if err is not None:
                print(f"  #{r['rank']:>2} terrain failed: {err}", file=sys.stderr)
                r["terrain"] = None
                continue
            r["terrain"] = out
            r["evidence"]["dig_spots_from_lidar"] = {
                "how": "Found automatically from 1 m bare-earth lidar; labels match pins on the map. "
                       "Check each one on the ground.",
                "lidar": out.get("lidar", {}).get("name"),
                "spots": [{k: v for k, v in s.items() if k not in ("lon", "lat", "strength")}
                          | {"tip": (hints or KIND_HINT)[s["kind"]]} for s in out["spots"]],
            }
    done = [r for r in todo if r.get("terrain") and r["terrain"].get("spots")]
    print(f"  lidar spots: {len(done)}/{len(todo)} stretches ({time.time() - t0:.0f}s)")
    return done
