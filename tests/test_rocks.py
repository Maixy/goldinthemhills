from datetime import date, datetime, timedelta
from types import SimpleNamespace

from gold.rocks import timing
from gold.rocks.build import _legal, _tideland_cat
from gold.rocks.inland import _inland_legal, _kinds
from gold.rocks.timing import TZ, _tide_quality, sun_times


def _row(**kw):
    base = dict(manager="", access_class="", tribal_share=0.0, tideland="", tideland_owner="", access_state_park=False,
                access_owner="", outer_coast=False, land_unit="", designation="")
    base.update(kw)
    return SimpleNamespace(**base)


def test_beach_legal_order():
    assert _legal(_row(manager="NPS"))[0] == "closed"
    assert _legal(_row(manager="SPR"))[0] == "verify"
    assert _legal(_row(tribal_share=0.8, manager="SPR"))[0] == "closed"  # tribal wins
    assert _legal(_row(tideland="Private Lands"))[0] == "private"
    assert _legal(_row(tideland="Private Lands", access_class="PUB1"))[0] == "check"  # public park on top
    assert _legal(_row(outer_coast=True, tideland="State Owned Aquatic Lands"))[0] == "verify"
    assert _legal(_row(manager="BLM"))[0] == "open"
    assert _legal(_row())[0] == "unknown"


def test_tideland_categories():
    assert _tideland_cat("PRIVATE UNKNOWN") == "Private Lands"
    assert _tideland_cat("LUMMI TRIBE") == "Tribal Lands"
    assert _tideland_cat("STATE OF WASHINGTON") == "State Owned Aquatic Lands"
    assert _tideland_cat("PORT OF SEATTLE") == "Ports"
    assert _tideland_cat("CITY OF OLYMPIA") == "Other Public Lands"
    assert _tideland_cat("UNDETERMINED") == ""


def test_material_matching():
    assert _kinds("Agate, jasper, and highly colored petrified wood occur abundantly") == ["petrified_wood", "agate_jasper"]
    assert _kinds("has also been called nephrite jade") == ["jade"]
    assert _kinds("Serpentinized peridotite") == []  # peridotite is rock, not peridot gem
    assert _kinds("Massive gamet as much as 10 ft thick") == ["garnet"]  # OCR typo in the source


def test_inland_legal_differs_from_panning():
    # DNR trust land is closed to gold panning but rockhounding is (probably) allowed.
    assert _inland_legal("closed", "WA DNR State Trust land: gold panning not allowed", "SDNR")[0] == "verify"
    assert _inland_legal("open", "", "USFS")[0] == "open"
    assert _inland_legal("closed", "National Park Service land", "NPS")[0] == "closed"


def test_sun_times_seattle():
    rise, sset = sun_times(date(2026, 6, 21), 47.6, -122.33)
    assert (rise.hour, sset.hour) == (5, 21)  # ~5:11 am, ~9:10 pm PDT
    rise, sset = sun_times(date(2026, 12, 21), 47.6, -122.33)
    assert (rise.hour, sset.hour) == (7, 16)


def test_tide_quality_is_relative_to_station_range():
    assert _tide_quality(-0.5, 10) == 1.0
    assert _tide_quality(1.2, 8) == 0.7  # outer coast
    assert _tide_quality(8.7, 13) == 0.0  # Puget Sound daytime "higher low" in winter
    assert _tide_quality(3.0, 13) == 0.4


def test_calendar_rates_storm_then_daylight_low(monkeypatch):
    d0 = date(2026, 12, 21)
    t_low = datetime(2026, 12, 22, 12, 0, tzinfo=TZ)
    monkeypatch.setattr(timing, "tides", lambda *a, **k: [(t_low - timedelta(hours=6), 8.0, "H"), (t_low, -0.5, "L")])
    monkeypatch.setattr(timing, "daily_storms", lambda *a, **k: {d0: {"wave_m": 6.0, "gust_ms": None, "source": "buoy"}})
    cal = timing.calendar({"lat": 47.0, "lon": -124.2, "tide_station": "x", "buoy": "y", "outer_coast": True,
                           "exposure_code": "VE"}, start=d0, days=3)
    day = {d["date"]: d for d in cal["days"]}
    assert day["2026-12-22"]["rating"] == "great"
    assert day["2026-12-22"]["storm"].startswith("6.0 m waves")
    assert day["2026-12-23"]["rating"] == "poor"  # no low tide that day in the fake table


def test_mineral_site_rules():
    from gold.rocks.sites import _kinds as site_kinds, _legal as site_legal, season

    assert site_kinds("Thulite occurs as lenses as much as 3 ft across") == ["thulite_epidote"]
    assert site_kinds("Fire opals reported to be large") == ["opal"]
    assert "opal" not in site_kinds("Opalized logs and log fragments")  # that's petrified wood
    assert site_kinds("Opalized logs and log fragments") == ["petrified_wood"]
    assert site_legal("SPR", "", "", False)[0] == "closed"
    assert site_legal("", "", "", False, "Ginkgo Petrified Forest State Park")[0] == "closed"  # named park, point off-parcel
    assert site_legal("BLM", "", "", False)[0] == "open" and "250 lb" in site_legal("BLM", "", "", False)[1]
    assert site_legal("USFS", "", "", True)[0] == "closed"  # tribal wins
    assert site_legal("", "", "", False)[0] == "private"
    assert season(1800, False)[1] == [7, 8, 9]
    assert 7 not in season(300, True)[1]  # east-side lowlands: skip the summer heat
