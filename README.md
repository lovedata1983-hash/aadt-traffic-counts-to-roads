# AADT traffic counts to road segments: match public volumes to your own road network

To attach AADT traffic counts to road segments, match each segment to the nearest count section that is the same kind of road and runs in the same direction, then split two-way volumes over the two directions. AADT is annual average daily traffic: vehicles per day, averaged over a year. This Python package does that with HPMS, the federal table of road volumes, and with Caltrans count locations. It returns the evidence for every match, so you can drop the weak ones.

```bash
pip install git+https://github.com/lovedata1983-hash/aadt-traffic-counts-to-roads.git
```

```python
import geopandas as gpd
import aadt_to_roads as a2r

roads = gpd.read_parquet('my_roads.parquet')  # segment_id, geometry, oneway, highway
# highway holds OpenStreetMap classes: main roads and ramps only, from motorway to tertiary
hpms = a2r.load_hpms('CA', 37)  # Los Angeles County, public data, about 3 minutes the first time
matches = a2r.match_aadt(roads, hpms)
matches['grade'] = a2r.add_match_grade(matches)
roads = roads.merge(matches, on='segment_id')
```

## Who is this for?

Data scientists and GIS analysts who have traffic counts on one road network and need them on another. Use it to:

- Add AADT to OpenStreetMap or your own road segments
- Split two-way volumes so that vehicles are not counted twice
- Find counts that look filled in before you use them

## What we found in Los Angeles County

We matched HPMS 2024 to 127,868 OpenStreetMap road segments and checked the result against sources the match does not use.

- **98.8% of freeway segments got the right route number** and 97.6% of streets got the same street name. The match never looks at names or numbers, so this is an independent check. Some of the other 2.4% of streets are the same street under another name (East Alosta Avenue is Route 66 in HPMS).
- **Adding up AADT on every line counts freeway traffic twice.** It gives 2.02 times the freeway vehicle-miles. With the split by direction the ratio is 1.01.
- **HPMS 2024 has one filled-in number on 94 miles of freeway.** Every section of I-405 and I-605 and most of I-710 in the county says 142,966 vehicles a day. Caltrans counts put I-405 at 267,357 on average.

## Why are my vehicle-miles too high? Two-way AADT on divided roads

HPMS gives one volume for both directions together. Most road networks draw a freeway as two lines, one per direction. Put the same AADT on both lines and each vehicle counts twice.

Vehicle-miles a day in Los Angeles County after the match, against the HPMS sections themselves:

| Roads | HPMS | Same AADT on every line | Split by direction |
|:--|--:|--:|--:|
| Freeways | 97.8 million | 197.4 million (2.02x) | 98.7 million (1.01x) |
| Other main roads | 98.2 million | 116.6 million (1.19x) | 89.4 million (0.91x) |
| Ramps | 6.0 million | 7.1 million (1.20x) | 7.1 million (1.20x) |
| Total | 201.9 million | 321.1 million (1.59x) | 195.2 million (0.97x) |

`match_aadt()` returns both: `aadt_source` is the number in HPMS, `aadt_direction` is the volume of your line. It halves the volume only when a one-way line matched a two-way section. Real one-way streets keep theirs. Half is an assumption: a day's traffic is close to balanced on most roads, an hour's traffic is not.

Other main roads stay under 1 because HPMS has collector roads that OpenStreetMap files under smaller classes, which this road file leaves out.

Carpool and express lanes need care too. Where they are drawn as their own lines they match the freeway next to them, but the freeway AADT already counts their vehicles. We left out 72 miles of them. Keep them in and the freeway total is 10% too high.

To check your own table, sum `aadt * miles` and compare it with the state's published total. For Los Angeles County, Caltrans publishes 193.3 million vehicle-miles a day for 2024, local streets included ([California Public Road Data 2024](https://dot.ca.gov/-/media/dot-media/programs/research-innovation-system-information/documents/hpms/hpms-2024-prd-a11y.pdf), Table 6).

## Can I trust the AADT in HPMS?

Mostly. Compare it with the counts before you use it.

| State highways in the county | Miles | HPMS mean AADT | Mean AADT from counts | Miles with the same value | Miles within 10% |
|:--|--:|--:|--:|--:|--:|
| I-405, repeated value | 48.2 | 142,966 | 267,357 | 0% | 4% |
| I-605, repeated value | 25.9 | 142,966 | 216,793 | 0% | 10% |
| I-710, repeated value | 19.6 | 142,966 | 190,047 | 0% | 5% |
| Other freeways | 417.2 | 180,523 | 179,602 | 84% | 93% |
| Other state highways | 311.4 | 24,779 | 25,858 | 77% | 85% |

The value 142,966 is not in the California file for 2023. There, I-405 has 40 different values on the same stretch with a mean of 267,091.

The published total contains the same number. State highways in the county add up to 96.85 million vehicle-miles a day in HPMS and 96.85 million in Caltrans' table. With counts on the 94 miles the total is 105.68 million, in line with earlier years:

| Year | Vehicle-miles a day on state highways | Source |
|:--|--:|:--|
| 2019 | 110.6 million | Caltrans, Table 6 |
| 2022 | 102.9 million | Caltrans, Table 6 |
| 2023 | 104.3 million | Caltrans, Table 6 |
| 2024 | 96.8 million | Caltrans, Table 6 |
| 2024 | 105.7 million | HPMS with the repeated value replaced by counts |

Find and fix such values before you match:

```python
counts = a2r.load_caltrans_counts('LA')
counts['route_number'] = counts['rte'].str.lstrip('0')
hpms['route_number'] = hpms['route_id'].str.extract(r'^SHS_(\d+)')[0].str.lstrip('0')

suspect = a2r.repeated_values(hpms)  # one AADT on 10 or more freeway miles and more than one route
from_counts = a2r.aadt_from_counts(hpms, counts)  # AADT between two count locations
fix = hpms['aadt'].isin(suspect['aadt']) & from_counts.notna()
hpms.loc[fix, 'aadt'] = from_counts[fix]
```

## How good is the match?

Each segment is tested at five points. A section counts when it is the right kind of road, within 100 feet (200 feet for freeways) and within 30 degrees of the segment's direction. The route with the most points wins.

| Grade | Rule | Street segments with the same name | Freeway segments with the same route number |
|:--|:--|--:|--:|
| A | At least 4 of 5 points agree, no other route in reach | 98.2% of 90,859 | 99.2% of 6,630 |
| B | At least 3 of 5 points agree | 88.2% of 4,118 | 86.5% of 126 |
| C | Fewer | 77.5% of 512 | 71.7% of 46 |

Some roads have no match: 2.5% of primary road miles, 6.4% of secondary, 7.8% of motorway and 27.7% of tertiary. Links between streets have almost none, because HPMS has ramp volumes almost only for freeways. `results/la_match_grades.csv` has every class.

The settings matter:

| Distance limit | Freeway limit | Direction limit | Road miles matched | Same street name | Vehicle-miles a day |
|:--|:--|:--|--:|--:|--:|
| 50 feet | 50 feet | 30 degrees | 78.2% | 97.7% | 143.5 million |
| 100 feet | 100 feet | 30 degrees | 85.4% | 97.6% | 187.7 million |
| **100 feet** | **200 feet** | **30 degrees** | **86.2%** | **97.6%** | **195.2 million** |
| 150 feet | 200 feet | 30 degrees | 86.8% | 97.5% | 195.9 million |
| 100 feet | 200 feet | 90 degrees (no check) | 87.7% | 93.6% | 197.4 million |

HPMS draws a freeway as one line, so a tight limit misses the outer lanes. Without the direction check, short segments at a junction take the volume of the cross street.

## Put count locations on the road network

```python
roads['route_number'] = ...  # '10' for I 10
on_road = a2r.attach_counts(counts, roads)  # nearest segment with the same route number, within 150 feet
```

We put 1,355 Caltrans locations on the matched roads (the three routes above left out). 93.2% landed on a segment of the same route, at a median distance of 5.6 feet. The AADT from HPMS was within 10% of the Caltrans values before or after the location at 90.5% of the 1,212 locations that had both. This checks the location more than the volume, because Caltrans supplies both tables.

## Which traffic volume data can I use for every road?

| Source | What it gives | What it lacks |
|:--|:--|:--|
| HPMS (Federal Highway Administration) | AADT per section for main roads in all states, free | Most local streets, hours, directions |
| State count programs such as Caltrans' | Values at count locations on state highways, free | Roads off the state system |
| [TomTom Traffic Volumes](https://docs.tomtom.com/historical-traffic-volumes/documentation/product-information/introduction?utm_source=github&utm_medium=referral&utm_content=aadt-traffic-counts-to-roads) | Modeled AADT per road segment with a value for each hour of the week | Free access, apart from samples |

TomTom has a free Traffic Volumes sample on [Databricks Marketplace](https://marketplace.databricks.com/details/402bfd69-8015-4d8b-8420-a1856792f9a1/TomTom_Traffic-Volumes) that covers sample areas such as Los Angeles. Its AADT is already per direction, so do not halve it. We did not use it here and this repository contains no TomTom data.

## Limits

- Many HPMS volumes are estimates or come from earlier years. Caltrans counts few locations all year and adjusts the rest.
- The Caltrans layer does not say which year its counts are from.
- A segment that crosses several sections gets the mean AADT of its test points. Split long segments first.
- Carpool and express lanes drawn as their own lines have to be found by their tags. Some have none.
- The names check covers 95,489 of the 127,868 segments: those with a street name on both sides.
- We tested one county. `load_hpms()` reads other states with the 2024 field names. Earlier years use other names.

## Run the tests and the example

```bash
git clone https://github.com/lovedata1983-hash/aadt-traffic-counts-to-roads.git && cd aadt-traffic-counts-to-roads
pip install -e ".[dev]"
pytest
python scripts/los_angeles.py     # downloads about 20 MB, writes results/
python scripts/check_2023.py      # the same freeways in HPMS 2023
```

Related: [road-network-geoparquet](https://github.com/lovedata1983-hash/road-network-geoparquet) has the road file used here. The code is under the Apache License 2.0. Data licenses are in [DATA_LICENSE.md](DATA_LICENSE.md).

## Function reference

| Name | What it does |
|:--|:--|
| `match_aadt` | Find the HPMS section next to each segment and take its AADT. |
| `add_match_grade` | Grade every match from A to C by how many points agree and whether another route is near. |
| `attach_counts` | Put each count location on the nearest segment with the same route number. |
| `vehicle_miles` | Vehicle-miles on an average day: AADT times the length in miles. |
| `repeated_values` | AADT values that cover many freeway miles on more than one route: a sign of a filled-in number, not a count. |
| `aadt_from_counts` | AADT for state highway sections from the count locations before and after them on the same route. |
| `load_hpms` | HPMS road sections with AADT for one county. |
| `load_caltrans_counts` | Caltrans AADT locations on state highways for one county code ('LA'). |

## Documentation and related resources

- [HPMS, federal road volumes and how they are collected](https://www.fhwa.dot.gov/policyinformation/hpms.cfm)
- [OpenStreetMap highway classes](https://wiki.openstreetmap.org/wiki/Key:highway)
- [TomTom Historical Traffic Volumes documentation](https://docs.tomtom.com/historical-traffic-volumes/documentation/product-information/introduction?utm_source=github&utm_medium=referral&utm_content=aadt-traffic-counts-to-roads)
- [road-network-geoparquet: a road network with AADT to test on](https://github.com/lovedata1983-hash/road-network-geoparquet)
- [awesome-traffic-data: where to get traffic, crash and flow data](https://github.com/lovedata1983-hash/awesome-traffic-data)
- [road-risk-features: traffic exposure per road segment for auto insurance pricing](https://github.com/lovedata1983-hash/road-risk-features)
