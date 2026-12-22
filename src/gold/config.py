"""Paths, region definition and version numbers shared by the pipeline, scorer and engine."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"  # downloaded source files (git-ignored)
BUILD = ROOT / "data" / "build"  # cleaned, clipped layers (git-ignored)
RUNS = ROOT / "runs"  # run state and published results (git-ignored: personal)
# Each mode publishes into its own folder, served by the viewer at /<mode>/.
GOLD_RUNS = RUNS / "goldpanning"
ROCK_RUNS = RUNS / "rockhounding"
PROMPTS = Path(__file__).resolve().parent / "prompts"

# Bump when the scoring logic changes, so runs record which engine made them.
ENGINE_VERSION = "0.1.0"

# Metric CRS for all distance and area work: UTM zone 10N covers western Washington.
CRS_METRIC = "EPSG:32610"
CRS_LATLON = "EPSG:4326"

# Western Washington: the counties west of the Cascade crest.
REGION_NAME = "western-washington"
REGION_COUNTIES = [
    "Whatcom", "Skagit", "Snohomish", "King", "Pierce", "Lewis", "Skamania", "Clark",
    "Cowlitz", "Wahkiakum", "Pacific", "Grays Harbor", "Mason", "Thurston", "Kitsap",
    "Jefferson", "Clallam", "Island", "San Juan",
]
WA_STATE_FIPS = "53"

# NHDPlus HR 4-digit hydrologic units that drain western Washington.
# 1711 Puget Sound; 1710 Washington/Oregon coast; 1708 Lower Columbia.

NHD_HU4 = ["1711", "1710", "1708"]
