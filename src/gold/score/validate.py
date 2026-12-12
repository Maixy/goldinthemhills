"""Does the scorer find gold it wasn't told about?

Hides a random share of documented placers from the evidence, rescores every reach, and
checks where the hidden placers' reaches rank. The v1 bar (docs/plan.md): at least 70% of
hidden placers land in the top 20% of comparable streams nearby, and big glacial lowland rivers don't crowd
the top.

Two views are reported:
  region   percentile among all reaches in western Washington
  local    percentile among pannable-size streams (order 3+, 1-6000 cfs) within 25 km:
           the honest test, since a run competes placers against similar streams nearby
"""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd

from gold.pipeline.build import load
from gold.score.features import compute_features, snap_placer
from gold.score.score import score


def validate(holdout: float = 0.3, seeds: int = 3, strict: bool = False) -> dict:
    gold = load("gold_sites")
    beach = gold[gold.is_placer & gold.is_beach]
    placers = gold[gold.is_placer & ~gold.is_beach]
    print(f"{len(beach)} ocean-beach placers left out (a different deposit type; not stream gold)")
    streams = load("streams")
    # Where each placer sits on the network, from the full stream set.
    p_idx = snap_placer(placers, streams, placers.uncertainty_m.clip(lower=300))
    placers = placers.assign(reach=p_idx.reindex(placers.index).fillna(-1).astype(int))
    placers = placers[placers.reach >= 0]
    print(f"{len(placers)} placers on the network; holding out {holdout:.0%} "
          f"{'of 10 km cells' if strict else 'of placers'} per seed, {seeds} seeds")

    rows = []
    for seed in range(seeds):
        rng = np.random.default_rng(seed)
        if strict:
            # Spatial blocking: hide every placer in randomly chosen 10 km cells, so a hidden
            # placer can't be found just because its neighbour on the same creek is visible.
            cell = (placers.geometry.x // 10_000).astype(int).astype(str) + "_" + (placers.geometry.y // 10_000).astype(int).astype(str)
            cells = cell.unique()
            chosen = rng.choice(cells, size=max(1, int(len(cells) * holdout)), replace=False)
            held = placers[cell.isin(chosen)]
            # Lode mines in those cells stay visible: they are the sources a prospector would know.
        else:
            held = placers.sample(frac=holdout, random_state=rng.integers(1 << 31))
        feats, _ = compute_features(exclude_site_ids=set(held.site_id), verbose=False)
        s = score(feats).score
        pct_region = s.rank(pct=True)
        mids = feats.geometry.interpolate(0.5, normalized=True)
        sindex = mids.sindex
        # Peers: pannable-size streams (order 3+, 1-6000 cfs). Tiny headwater channels would
        # make any medium stream look good, so they are left out of the comparison.
        peer = ((feats.order >= 3) & feats.flow_cfs.between(1, 6000)).to_numpy()
        for _, p in held.iterrows():
            i = p.reach
            near = sindex.query(mids.iloc[i].buffer(25_000), predicate="intersects")
            near = near[peer[near]]
            local = (s.iloc[near] < s.iloc[i]).mean() if len(near) else np.nan
            rows.append({"seed": seed, "site": p["name"], "county": p.county, "score": s.iloc[i],
                         "region_pct": pct_region.iloc[i] * 100, "local_pct": local * 100})
        top = feats.assign(score=s).nlargest(int(len(s) * 0.01), "score")
        glacial_low = ((top.lith_class == "glacial") & (top.elev_m < 150)).mean()
        print(f"seed {seed}: held out {len(held)}; "
              f"top-1% reaches that are glacial lowland: {glacial_low:.1%}")

    df = pd.DataFrame(rows)
    res = {
        "held_out": len(df),
        "region_top20": float((df.region_pct >= 80).mean()),
        "local_top20": float((df.local_pct >= 80).mean()),
        "region_median_pct": float(df.region_pct.median()),
        "local_median_pct": float(df.local_pct.median()),
    }
    print(f"\nheld-out placers in the top 20% of reaches: region {res['region_top20']:.0%}, "
          f"local (25 km) {res['local_top20']:.0%}   [bar: 70%]")
    print(f"median percentile: region {res['region_median_pct']:.1f}, local {res['local_median_pct']:.1f}")
    print("\nlowest-ranked held-out placers (what the scorer misses):")
    worst = df.sort_values("local_pct").drop_duplicates("site").head(12)
    print(worst.round(1).to_string(index=False))
    return res
