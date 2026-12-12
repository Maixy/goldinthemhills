import numpy as np
import pandas as pd

from gold.score.legal import _Sections


def _river():
    # "sultan river": 20 reaches of 1 km, reach k spans km k..k+1 from the mouth (path_km = 100 + k).
    # "elk creek" joins at the top of reach 15 (km 16).
    n = 20
    f = pd.DataFrame({
        "name": ["Sultan River"] * n + ["Elk Creek"],
        "hydroseq": list(range(1, n + 1)) + [100],
        "dn_hydroseq": [0] + list(range(1, n)) + [16],
        "level_path": [1] * n + [2],
        "path_km": [100.0 + k for k in range(n)] + [116.0],
        "length_km": [1.0] * (n + 1),
    })
    names = f.name.str.lower().to_numpy()
    rules = pd.DataFrame({"qualifier": [
        "Mouth to Diversion Dam at river mile 9.4",          # 0 .. 15.1 km
        "Diversion Dam to Elk Creek",                        # 15.1 .. 16 km
        "Upstream of Elk Creek",                             # 16 km ..
    ]})
    return f, names, rules


def test_sections_by_river_mile_and_tributary():
    f, names, rules = _river()
    s = _Sections(f, names, rules)
    rows = [0, 1, 2]
    assert s.resolve(3, rows) == [0]     # km 3.5
    assert s.resolve(15, rows) == [1]    # km 15.5: between the dam (15.1) and Elk Creek (16)
    assert s.resolve(18, rows) == [2]    # km 18.5


def test_unresolvable_landmark_keeps_all():
    f, names, _ = _river()
    rules = pd.DataFrame({"qualifier": ["Mouth to Wallace Falls", "Upstream of Wallace Falls"]})
    assert _Sections(f, names, rules).resolve(5, [0, 1]) is None
