"""Los Angeles County: AADT on 127,868 OpenStreetMap road segments (128,282 less the express lanes), with the checks behind it.

  python scripts/los_angeles.py

1. The HPMS file against the county totals that Caltrans publishes.
2. One AADT that covers 94 freeway miles, replaced with Caltrans counts.
3. Vehicle-miles after the match, with and without the split by direction.
4. Route numbers and street names, which the matching never looks at.
5. Caltrans count locations put on the matched roads.
6. What changes with the distance limit and the direction check.

The first run downloads the HPMS sections (about 4 minutes), the Caltrans locations and the road file into data/raw.
"""

import pathlib
import re

import geopandas as gpd
import numpy as np
import pandas as pd
import requests

import aadt_to_roads as a2r

ROOT = pathlib.Path(__file__).resolve().parents[1]
RAW, RESULTS = ROOT / 'data/raw', ROOT / 'results'
ROADS_URL = 'https://raw.githubusercontent.com/lovedata1983-hash/road-network-geoparquet/main/data/sample/la_county_roads_aadt_sample.parquet'
# California Public Road Data 2024, Table 6 (page 52), Los Angeles: daily vehicle-miles of travel and maintained miles
OFFICIAL = {'State highways': (96_849_190, 836.56), 'All public roads': (193_301_050, 22_308.64)}

roads_path = RAW / 'la_county_roads_aadt_sample.parquet'
if not roads_path.exists():
  roads_path.parent.mkdir(parents=True, exist_ok=True)
  r = requests.get(ROADS_URL, headers={'User-Agent': 'aadt-to-roads/0.1'}, timeout=300)
  r.raise_for_status()
  roads_path.write_bytes(r.content)
roads = gpd.read_parquet(roads_path, columns=['segment_id', 'highway', 'name', 'ref', 'oneway', 'length_m', 'geometry'])
# express and carpool lanes drawn as their own line carry vehicles that the freeway AADT already counts
express = roads['ref'].fillna('').str.contains('EXPR')
print('express lane miles left out', round(roads.loc[express, 'length_m'].sum() / 1609.344, 1), 'segments', int(express.sum()))
roads = roads[~express].reset_index(drop=True)
hpms = a2r.load_hpms('CA', 37, cache=RAW)
counts = a2r.load_caltrans_counts('LA', cache=RAW)

# --- 1. Is the source right? HPMS against the published county table
hpms['miles'] = hpms['end_point'] - hpms['begin_point']
hpms['vmt'] = hpms['aadt'] * hpms['miles']
ramp = hpms['facility_type'] == 4
state = ~ramp & (hpms['ownership'] == 1)
rows = [
  {
    'roads': 'State highways without ramps',
    'hpms_vmt': hpms.loc[state, 'vmt'].sum(),
    'hpms_miles': hpms.loc[state, 'miles'].sum(),
    'official_vmt': OFFICIAL['State highways'][0],
    'official_miles': OFFICIAL['State highways'][1],
  },
  {
    'roads': 'All sections without ramps',
    'hpms_vmt': hpms.loc[~ramp, 'vmt'].sum(),
    'hpms_miles': hpms.loc[~ramp, 'miles'].sum(),
    'official_vmt': OFFICIAL['All public roads'][0],
    'official_miles': OFFICIAL['All public roads'][1],
  },
  {'roads': 'Ramps', 'hpms_vmt': hpms.loc[ramp, 'vmt'].sum(), 'hpms_miles': hpms.loc[ramp, 'miles'].sum()},
]
source = pd.DataFrame(rows)
source['hpms_share_of_official'] = source['hpms_vmt'] / source['official_vmt']
source.round(4).to_csv(RESULTS / 'la_hpms_vs_official.csv', index=False)
print(source.round(3).to_string(), '\n')

# --- 2. Is every AADT a real one? Compare state highways with the Caltrans count locations
counts['route_number'] = counts['rte'].str.lstrip('0')
hpms['route_number'] = hpms['route_id'].str.extract(r'^SHS_(\d+)')[0].str.lstrip('0')
hpms['count_aadt'] = a2r.aadt_from_counts(hpms, counts)
repeated = a2r.repeated_values(hpms)
repeated.round(3).to_csv(RESULTS / 'la_repeated_aadt.csv', index=False)
print(repeated.to_string(), '\n')
flat = hpms['aadt'].isin(repeated['aadt']) & ~ramp & (hpms['f_system'] <= 2)
compared = hpms[state & hpms['count_aadt'].notna()].copy()
compared['part'] = np.select(
  [flat[compared.index], compared['f_system'] <= 2], [compared['route_id'].str[4:7].str.lstrip('0').radd('Repeated value, route '), 'Other freeways'], 'Other state highways'
)


def agreement(g):
  off = (g['aadt'] / g['count_aadt'] - 1).abs()
  return pd.Series(
    {
      'miles': g['miles'].sum(),
      'hpms_vmt': g['vmt'].sum(),
      'count_vmt': (g['count_aadt'] * g['miles']).sum(),
      'mean_aadt_hpms': g['vmt'].sum() / g['miles'].sum(),
      'mean_aadt_counts': (g['count_aadt'] * g['miles']).sum() / g['miles'].sum(),
      'same_value': g['miles'][off < 0.005].sum() / g['miles'].sum(),
      'within_10_percent': g['miles'][off <= 0.1].sum() / g['miles'].sum(),
    }
  )


against = compared.groupby('part')[['miles', 'vmt', 'aadt', 'count_aadt']].apply(agreement)
against.round(4).to_csv(RESULTS / 'la_hpms_vs_counts.csv')
print(against.round(3).to_string(), '\n')
hpms['aadt_hpms'] = hpms['aadt']
fix = flat & hpms['count_aadt'].notna()
hpms.loc[fix, 'aadt'] = hpms.loc[fix, 'count_aadt']
hpms['vmt'] = hpms['aadt'] * hpms['miles']
totals = pd.DataFrame(
  [
    {'year': y, 'state_highways_vmt': v, 'source': src}
    for y, v, src in [
      (2019, 110_583_740, 'California Public Road Data 2019, Table 6'),
      (2022, 102_922_340, 'California Public Road Data 2022, Table 6'),
      (2023, 104_259_250, 'California Public Road Data 2023, Table 6'),
      (2024, 96_849_190, 'California Public Road Data 2024, Table 6'),
      (2024, round(hpms.loc[state, 'vmt'].sum()), 'HPMS 2024 with the repeated value replaced by Caltrans counts'),
    ]
  ]
)
totals.to_csv(RESULTS / 'la_state_highway_vmt.csv', index=False)
print(totals.to_string(), '\n')

# --- 3. Attach AADT and add up vehicle-miles three ways
m = a2r.match_aadt(roads, hpms)
m['grade'] = a2r.add_match_grade(m)
t = roads.drop(columns='geometry').merge(m, on='segment_id')
t['miles'] = t['length_m'] / a2r.match.MILE
t['group'] = t['highway'].map(a2r.OSM_GROUP)
t['vmt_two_way_on_every_line'] = t['aadt_source'] * t['miles']
t['vmt_direction'] = t['aadt_direction'] * t['miles']
hpms['group'] = np.select([ramp, hpms['f_system'] <= 2], ['ramp', 'freeway'], 'other')
t['hpms_group'] = t['group'].replace({'main': 'other', 'street': 'other'})
vmt = t.groupby('hpms_group').agg(
  segments=('segment_id', 'size'), miles=('miles', 'sum'), vmt_two_way_on_every_line=('vmt_two_way_on_every_line', 'sum'), vmt_direction=('vmt_direction', 'sum')
)
vmt['hpms_vmt'] = hpms.groupby('group')['vmt'].sum()
vmt.loc['total'] = vmt.sum()
for c in ('vmt_two_way_on_every_line', 'vmt_direction'):
  vmt[c + '_ratio'] = vmt[c] / vmt['hpms_vmt']
vmt.round(3).to_csv(RESULTS / 'la_vehicle_miles.csv')
print(vmt.round(3).to_string(), '\n')


# --- 4. Route numbers and street names as an independent check
def numbers(ref):
  return set(re.findall(r'\d+', ref)) if isinstance(ref, str) else set()


SUFFIX = {
  'AVENUE',
  'AVE',
  'AV',
  'BOULEVARD',
  'BLVD',
  'BL',
  'STREET',
  'ST',
  'ROAD',
  'RD',
  'DRIVE',
  'DR',
  'LANE',
  'LN',
  'PLACE',
  'PL',
  'WAY',
  'WY',
  'PARKWAY',
  'PKWY',
  'HIGHWAY',
  'HWY',
  'COURT',
  'CT',
  'NORTH',
  'SOUTH',
  'EAST',
  'WEST',
  'N',
  'S',
  'E',
  'W',
  'CANYON',
  'CYN',
  'TERRACE',
  'TER',
  'CIRCLE',
  'CIR',
  'THE',
  'FREEWAY',
  'FWY',
}


def words(text):
  """Street name without direction, type of street and punctuation: 'E WHITTIER BLVD' gives 'WHITTIER'."""
  kept = [w for w in re.findall(r'[A-Z0-9]+', text.upper()) if w not in SUFFIX]
  return ' '.join(re.sub(r'^0+', '', w) for w in kept)


route_name = t['route_id'].str.extract(r'^[A-Z]+_[A-Z]+_(.+)_[PS]$')[0]
route_no = t['route_id'].str.extract(r'^SHS_(\d+)')[0].str.lstrip('0')
free = t[(t['group'] == 'freeway') & t['ref'].notna() & route_no.notna()].assign(
  ok=lambda d: [n in numbers(r) for n, r in zip(route_no[d.index], d['ref'], strict=True)], check='freeway route number'
)
street = t[t['group'].isin(['main', 'street']) & t['name'].notna() & route_name.notna()]
street = street.assign(a=street['name'].map(words), b=route_name[street.index].map(words))
street = street[(street['a'] != '') & (street['b'] != '')].assign(ok=lambda d: d['a'] == d['b'], check='street name')
checked = pd.concat([free, street])
quality = checked.groupby(['check', 'grade']).agg(segments=('ok', 'size'), miles=('miles', 'sum'), same=('ok', 'mean')).reset_index()
overall = checked.groupby('check').agg(segments=('ok', 'size'), miles=('miles', 'sum'), same=('ok', 'mean')).reset_index().assign(grade='all')
quality = pd.concat([quality, overall]).sort_values(['check', 'grade'])
quality.round(4).to_csv(RESULTS / 'la_match_check.csv', index=False)
print(quality.round(4).to_string(index=False), '\n')

grades = t.groupby(['highway', 'grade'])['miles'].sum().unstack(fill_value=0)
grades = grades.div(grades.sum(axis=1), axis=0).assign(miles=t.groupby('highway')['miles'].sum(), median_feet=t.groupby('highway')['match_feet'].median())
grades.round(3).to_csv(RESULTS / 'la_match_grades.csv')
print(grades.round(3).to_string(), '\n')

# --- 5. Caltrans count locations (routes with the repeated value left out: their AADT now comes from these counts)
counts = counts[~counts['route_number'].isin(hpms.loc[flat, 'route_number'])].reset_index(drop=True)
state_roads = roads[['segment_id', 'ref', 'geometry']].assign(route_number=roads['ref'].map(lambda r: sorted(numbers(r))))
state_roads = state_roads.explode('route_number')
at = pd.concat([counts.drop(columns='geometry').reset_index(drop=True), a2r.attach_counts(counts, state_roads)], axis=1)
at = at.merge(m[['segment_id', 'aadt_source', 'grade']], on='segment_id', how='left')
low, high = at[['back_aadt', 'ahead_aadt']].min(axis=1), at[['back_aadt', 'ahead_aadt']].max(axis=1)
usable = at['aadt_source'].notna() & high.gt(0)
gap = np.where(at['aadt_source'] < low, low - at['aadt_source'], np.where(at['aadt_source'] > high, at['aadt_source'] - high, 0)) / high
gap = pd.Series(gap, index=at.index)[usable]
summary = pd.DataFrame(
  [
    {
      'locations': len(at),
      'on_a_road_with_the_same_route_number': int(at['segment_id'].notna().sum()),
      'with_matched_aadt': int(usable.sum()),
      'median_feet': at['count_feet'].median(),
      'between_back_and_ahead': (gap == 0).mean(),
      'within_10_percent': (gap <= 0.1).mean(),
      'off_by_more_than_25_percent': (gap > 0.25).mean(),
    }
  ]
)
summary.round(4).to_csv(RESULTS / 'la_caltrans_check.csv', index=False)
print(summary.round(3).T.to_string(), '\n')

# --- 6. Settings: distance limit and direction check
rows = []
for feet, free_feet, angle in [(50, 50, 30), (100, 100, 30), (100, 200, 30), (150, 200, 30), (100, 200, 90)]:
  x = t[['segment_id', 'name', 'ref', 'group', 'miles']].merge(a2r.match_aadt(roads, hpms, max_feet=feet, freeway_feet=free_feet, max_angle=angle), on='segment_id')
  nm, no = x['route_id'].str.extract(r'^[A-Z]+_[A-Z]+_(.+)_[PS]$')[0], x['route_id'].str.extract(r'^SHS_(\d+)')[0].str.lstrip('0')
  s = x['group'].isin(['main', 'street']) & x['name'].notna() & nm.notna()
  f = (x['group'] == 'freeway') & x['ref'].notna() & no.notna()
  rows.append(
    {
      'max_feet': feet,
      'freeway_feet': free_feet,
      'max_angle': angle,
      'share_of_miles_matched': x.loc[x['aadt_source'].notna(), 'miles'].sum() / x['miles'].sum(),
      'same_street_name': np.mean([words(p) == words(q) for p, q in zip(x.loc[s, 'name'], nm[s], strict=True)]),
      'same_route_number': np.mean([p in numbers(q) for p, q in zip(no[f], x.loc[f, 'ref'], strict=True)]),
      'vmt_direction': (x['aadt_direction'] * x['miles']).sum(),
    }
  )
settings = pd.DataFrame(rows)
settings.round(4).to_csv(RESULTS / 'la_settings.csv', index=False)
print(settings.round(4).to_string(index=False))

(ROOT / 'data/out').mkdir(exist_ok=True)
roads.merge(m, on='segment_id').to_parquet(ROOT / 'data/out/la_roads_with_aadt.parquet', compression='zstd')
