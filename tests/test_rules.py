from gold.rules.gold_and_fish import parse
from gold.score.legal import is_open_on

PAGE = """\
Authorized Work Times
                    Water Resource Inventory Area (WRIA) in parentheses        Between These Dates
Snohomish County                                                              July 16-September 15
Snohomish River (07.0012) Upstream of Highway 9                               August 1-August 15
   Sultan River (07.0881) Diversion Dam to anadromous fish blockage at river mile 15.7 (0.7 river miles     August 1-August 31
                          downstream from Culmback Dam)
   Sultan River (07.0881) Upstream of Elk Creek                               July 16-February 28
   Snoqualmie River Mouth to Falls (07.0219)                                  August 1-August 15
   All other Snohomish River tributaries                                      August 1-August 31
\f                    Water Resource Inventory Area (WRIA) in parentheses        Between These Dates
Whatcom County                                                                July 16-August 15
Nooksack River (01.0120)                                                      Submit Application
"""


def test_parse_tree_and_wraps():
    rows = parse(PAGE)
    by = {(r.county, r.name, r.qualifier): r for r in rows}
    assert rows[0].name == "Snohomish County (general)" and rows[0].start == "07-16" and rows[0].end == "09-15"
    sultan = [r for r in rows if r.name == "Sultan River"]
    assert len(sultan) == 2
    # The wrapped reach description joins the row it belongs to, not the next row's name.
    assert sultan[0].qualifier.endswith("downstream from Culmback Dam)")
    assert sultan[1].qualifier == "Upstream of Elk Creek" and sultan[1].end == "02-28"
    assert sultan[0].parent_line == next(r.line for r in rows if r.name == "Snohomish River")
    # A qualifier written before the WRIA number is split off the name.
    assert ("Snohomish", "Snoqualmie River", "Mouth to Falls") in by
    nook = next(r for r in rows if r.name == "Nooksack River")
    assert nook.county == "Whatcom" and nook.status == "submit-application"


def test_open_window_wraps_new_year():
    assert is_open_on("08-01", "02-28", "12-11") is True
    assert is_open_on("08-01", "02-28", "03-01") is False
    assert is_open_on("07-16", "09-15", "08-01") is True
    assert is_open_on("07-16", "09-15", "12-11") is False
    assert is_open_on("", "", "08-01") is None
