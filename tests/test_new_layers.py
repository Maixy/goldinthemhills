from datetime import date

import numpy as np
import pandas as pd

from gold.flows.gauges import _stream_name, summarize
from gold.history.bulletin42 import parse
from gold.history.match import stream_accounts
from gold.spots.terrain import _decreasing

SAMPLE = """
                   LODE GOLD OCCURRENCES
SNOHOMISH COUNTY
  Ben Butler (43)
     Loe: NE 1/4 sec. 6, (28-llE), on W. side of Silver Cr. Ore: Gold.
                   PLACER GOLD OCCURRENCES
SNOHOMISH COUNTY
  Horseshoe Bend Placer (38)
    Loe: Sec. 8, (28-8E), on Sultan R. 5 mi. N. of the town of
Sultan. Ore: Coarse gold. Assays: Av. values 25c to
40c per yd. Ref: 14, p. 51.
  Shirley Placer
   Loe: On the N. Fk. of Skykomish R. near Galena. Ore: Gold. Ref: 14.
  Sultan Placer (40)
   Loe: NWl/4 sec. 5, (27-8E), on Skykomish R., S. of the town
of Sultan. Ore: Gold. Ref: 14. p. 51.
Brod-Hurst Placer
   Loe: Marcus dist. Ore: Gold.
        Placer GoLd Occurrences-Stevens Connty                      131
                BIBLIOGRAPHY FOR OCCURRENCES
"""


def test_bulletin_parse_counties_and_fields():
    df = parse(SAMPLE)
    assert list(df.name) == ["Ben Butler", "Horseshoe Bend Placer", "Shirley Placer", "Sultan Placer",
                             "Brod-Hurst Placer"]
    assert list(df.section) == ["lode", "placer", "placer", "placer", "placer"]
    # Alphabetical reset + the Stevens running head move Brod-Hurst out of Snohomish.
    assert list(df.county) == ["Snohomish"] * 4 + ["Stevens"]
    hb = df[df.name == "Horseshoe Bend Placer"].iloc[0]
    assert "Coarse gold" in hb.f_ore and "(28-8E)" in hb.f_loc


def test_stream_accounts_respect_forks():
    df = parse(SAMPLE)
    names = lambda s: [a["name"] for a in stream_accounts(df, s, "Snohomish")]
    assert names("Sultan River") == ["Horseshoe Bend Placer"]
    assert names("North Fork Skykomish River") == ["Shirley Placer"]
    assert names("Skykomish River") == ["Sultan Placer"]
    assert names("South Fork Skykomish River") == []


def test_decreasing_ignores_single_pit():
    y = np.array([10, 9.5, 9, 3, 8.5, 8, 7.5])
    out = _decreasing(y)
    assert np.all(np.diff(out) <= 1e-9)
    assert out[-1] > 5  # one deep pixel must not drag the whole bed down


def test_gauge_stream_names():
    assert _stream_name("SOUTH FORK SKYKOMISH RIVER NEAR MILLER RIVER, WA") == "South Fork Skykomish River"
    assert _stream_name("NF TOLT RIVER ABOVE YELLOW CREEK NR CARNATION, WA") == "North Fork Tolt River"


def test_summarize_low_months_and_floods():
    idx = pd.date_range("1995-10-01", "2026-12-01", freq="D")
    base = 100 + 80 * np.cos((idx.day_of_year - 15) / 365 * 2 * np.pi)  # high in winter, low in summer
    s = pd.Series(base, index=idx)
    s[pd.Timestamp("2025-12-10")] = 2000  # a big flood last winter
    out = summarize(s, scale=0.5, today=date(2026, 12, 12))
    assert set(out["low_water_months"]) <= {"Jun", "Jul", "Aug", "Sep"}
    last = out["floods"][0]
    assert last["season"] == "2025-26 winter" and last["vs_typical_yearly_peak"] > 5
