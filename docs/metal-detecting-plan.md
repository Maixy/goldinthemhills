# Metal detecting plan

Status: draft for discussion (2026-12-13). Nothing built yet. Would live at **`/metaldetecting`**, alongside the other modes, with ZIP-and-radius generation from the command line (`gold detect run --zip … --miles …`).

## Goal and the honest constraint

Old townsites, mining camps and homesteads are the classic targets, but in Washington they're mostly off-limits:

- **State law, public and private land:** digging into an archaeological or historic site without a DAHP permit is a class C felony, on public and private land alike (RCW 27.53.060).
- **Federal law:** ARPA protects material over 100 years old on federal and tribal land. Forest Service rules (36 CFR 261.9) go further and bar removing any historic or archaeological artifact, which the Forest Service defines as 50 years or older.

So the tool should point you to where detecting is both legal and productive, and keep you away from historic sites rather than toward them. Three kinds of target:

1. **Modern losses (first mode):** coins, rings and jewelry at swimming beaches and busy parks. Beaches pay best after storms strip the sand, which reuses the rockhounding storm and tide logic.
2. **Gold nuggets:** the Forest Service treats detecting for gold as prospecting under the mining laws (36 CFR 228), not as treasure hunting. This reuses the gold tool's ranking, adds a detector-specific filter (coarse gold, bedrock exposure), and keeps the claim warnings.
3. **Historic sites: left out entirely** (decided). The tool doesn't map them, score them or mention them. Results near a known historic place get no special flag either; the standard warning about RCW 27.53 and reporting historic finds is on every result.

## Rules found (checked 2026-12-13)

| Land | Rule | Source |
|---|---|---|
| **Washington State Parks** | Allowed **only in selected parks and posted areas**, in daylight, after registering with park staff. Hand tools only: probes or screwdrivers up to 2 in wide and perforated sand scoops up to 6 × 8 in. Only small contemporary items may be kept. Anything that looks historic must be left in place and reported. | WAC 352-32-235 (read in full) |
| **National parks** | Possessing or using a metal detector is prohibited. | 36 CFR 2.1(a)(7) (general NPS rule, from memory; to confirm in the Olympic compendium) |
| **National forest** | Detecting isn't banned. Removing anything 50+ years old, or anything from a historic or archaeological site, is. Report historic finds. Detecting for gold is prospecting. Local forest rules may restrict it further. | Forest Service "metal detecting" page; 36 CFR 261.9, 261.2 |
| **Federal land generally** | ARPA: nothing over 100 years old. | ARPA |
| **Any land in WA** | Digging into an archaeological or historic site needs a DAHP permit (felony otherwise). Surface finds that aren't part of a site aren't covered. Nothing allows trespass. | RCW 27.53.060 |
| **City and county parks** | Rules vary by city and county; each needs its own lookup. | — |
| **Tribal land** | Excluded. | — |
| **Private land** | Owner's permission only, and RCW 27.53 still applies. | — |

## Data sources

| Need | Source | Status |
|---|---|---|
| State parks that allow detecting | WA State Parks' list of designated parks (the rule says designated areas are posted; the list itself still needs finding) | To find |
| Swimming beaches, busy parks | OSM (beaches, `leisure=park`, swimming areas, playgrounds, picnic sites, lifeguard stations); Ecology public beach access points | OSM already in the pipeline |
| Storm sand loss | Tides and buoys from the rockhounding plan | Shared |
| Gold-nugget mode | The gold tool's ranking and lidar spots | Exists |
| Archaeological sites | DAHP's WISAARD database is restricted, not public. We can't check against it, so every result needs the warning. | — |

## Scoring (modern losses)

Unit: a beach or park polygon with public access where detecting is legal or likely legal. Signals:
1. **Legal:** a designated state park area, or a city or county park whose rules allow it. Unknown is shown with a warning.
2. **Use intensity, as a proxy for losses:** swimming beach, lifeguard station, picnic area, campground, event lawn; size and nearby population.
3. **Beach dynamics:** sand beaches that lose sand in storms (ShoreZone type, open exposure), plus the rockhounding go-day logic. The best days are low tide after a storm, when old losses are closer to the surface.
4. **Recency:** summer crowds deposit, and winter storms expose. The calendar shows this.

**Where on the site:** towel lines above the high-water mark, the wet sand at the low-tide line, swim-area entry points, under swings, and around picnic tables. Each of those can be drawn from OSM features.

## Scoring (gold-nugget mode)

Reuse the gold run, re-weighted toward coarse gold:
- 1955 accounts that say "coarse gold" or nuggets.
- Bedrock exposure in the lidar narrows.
- Old placer tailings (lidar hummocks, to add).
- Claim and Gold and Fish warnings as in the gold tool. The pamphlet regulates in-water work; dry-bench detecting has different rules, to check.

## Validation

There's no public dataset of finds, so the scoring can't be tested against held-out finds the way the gold tool is.
- **Legal correctness:** test that state parks show "allowed" only where designated, and national parks always show "closed".
- **Field loop:** your own trips.

## Phases

| # | Goal | Main work |
|---|---|---|
| 0 | Legal answers (runs alongside) | Find the State Parks list of designated detecting areas; confirm the NPS rule; start the city and county rules table with the parks near the first test ZIP |
| 1 | Legal layer | Per-land-manager rule table; designated state park areas |
| 2 | Candidates + scoring | OSM beaches and parks, use-intensity signals, shoreline dynamics |
| 3 | Timing | Reuse tides and storms; seasonal crowd and storm cycle |
| 4 | Run + notes + viewer | `/metaldetecting` page; notes covering etiquette (fill holes, pack out trash) and what to do with historic finds |
| 5 | Gold-nugget mode (later) | Re-weighted gold run with the coarse-gold filter; check the rules for detecting on dry bench gravels |

Depends on the rockhounding refactor and its shoreline and tide layers.

## Decisions (2026-12-13)

1. **First mode: modern losses at beaches and parks.** Gold nuggets come later as a second mode.
2. **Historic places are left out entirely**: no historic-map layer and no "avoid" markers.
3. **City and county park rules are researched where possible.** For the parks that make a run's results, look up the city or county code and record it with a source link and the date checked. Where nothing can be found, show "check local rules" with a warning. The findings go in a small rules table in the repo, so they're reused across runs and can be re-checked.
