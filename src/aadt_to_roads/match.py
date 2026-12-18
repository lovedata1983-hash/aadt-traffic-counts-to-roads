"""Attach two-way AADT from HPMS sections to your own road segments, with the evidence for every match."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

ONE_WAY, TWO_WAY, RAMP = 1, 2, 4  # HPMS facility_type
MILE = 1609.344
FEET = 0.3048

# OpenStreetMap highway values and the kind of HPMS section each one may match
OSM_GROUP = {
  'motorway': 'freeway',
  'trunk': 'main',
  'primary': 'street',
  'secondary': 'street',
  'tertiary': 'street',
  'motorway_link': 'ramp',
  'trunk_link': 'ramp',
  'primary_link': 'ramp',
  'secondary_link': 'ramp',
  'tertiary_link': 'ramp',
}


def _allowed(sections: pd.DataFrame, group: str) -> pd.Series:
  ramp = sections['facility_type'] == RAMP
  if group == 'freeway':
    return ~ramp & (sections['f_system'] <= 2)
  if group == 'main':
    return ~ramp & (sections['f_system'] <= 3)
  if group == 'street':
    return ~ramp & (sections['f_system'] >= 3)
  if group == 'ramp':
    return ramp
  raise ValueError(f'unknown road group {group!r}: use freeway, main, street or ramp')


def _bearing(lines: np.ndarray, at: np.ndarray, reach: float = 10) -> np.ndarray:
  """Direction of a line around a distance along it, in degrees from 0 to 180 (a line has no forward side)."""
  length = shapely.length(lines)
  a = shapely.line_interpolate_point(lines, np.clip(at - reach, 0, length))
  b = shapely.line_interpolate_point(lines, np.clip(at + reach, 0, length))
  return np.degrees(np.arctan2(shapely.get_y(b) - shapely.get_y(a), shapely.get_x(b) - shapely.get_x(a))) % 180


def match_aadt(segments: gpd.GeoDataFrame, sections: gpd.GeoDataFrame, max_feet: float = 100, freeway_feet: float = 200, max_angle: float = 30, points: int = 5) -> pd.DataFrame:
  """Find the HPMS section next to each segment and take its AADT.

  segments needs segment_id, geometry, oneway (True when the line carries one direction) and road_group
  (freeway, main, street or ramp) or an OpenStreetMap highway column.

  Each segment is tested at several points. A section counts at a point when it is of the right kind, within
  max_feet (freeway_feet for freeways, where the source draws one line for two directions that can lie far apart)
  and runs in the same direction within max_angle degrees. The route with the most points wins.

  Leave out carpool and express lanes that your network draws as separate lines: their vehicles are already in the
  volume of the freeway next to them.

  Returns one row per segment:
    aadt_source       AADT as HPMS gives it (both directions together on a two-way road)
    aadt_direction    AADT for this line: half of aadt_source when a one-way line matched a two-way section
    route_id          HPMS route
    point_share       share of the test points that agree on that route
    match_feet        median distance to the section
    match_angle       median difference in direction, in degrees
    other_route_share share of the test points where a different route was within reach
  """
  crs = segments.estimate_utm_crs()
  seg = segments.reset_index(drop=True).to_crs(crs)
  group = seg['road_group'] if 'road_group' in seg else seg['highway'].map(OSM_GROUP)
  if group.isna().any():
    raise ValueError('some segments have no road group: drop them or set road_group yourself')
  sections = sections.reset_index(drop=True).to_crs(crs)
  lines = seg.geometry.to_numpy()
  found = []
  for name in group.unique():
    sec = sections[_allowed(sections, name)]
    rows = np.flatnonzero(group == name)
    if not len(sec) or not len(rows):
      continue
    share = (np.arange(points) + 0.5) / points
    i = np.repeat(rows, points)
    at = np.tile(share, len(rows)) * shapely.length(lines[i])
    pts = shapely.line_interpolate_point(lines[i], at)
    p, s = sec.sindex.query(pts, predicate='dwithin', distance=(freeway_feet if name == 'freeway' else max_feet) * FEET)
    other = sec.geometry.to_numpy()[s]
    angle = np.abs(_bearing(lines[i[p]], at[p]) - _bearing(other, shapely.line_locate_point(other, pts[p])))
    found.append(
      pd.DataFrame(
        {
          'seg': i[p],
          'pt': p + points * 10_000_000 * (len(found) + 1),
          'route_id': sec['route_id'].to_numpy()[s],
          'aadt': sec['aadt'].to_numpy()[s],
          'facility_type': sec['facility_type'].to_numpy()[s],
          'feet': shapely.distance(pts[p], other) / FEET,
          'angle': np.minimum(angle, 180 - angle),
        }
      )
    )
  out = pd.DataFrame({'segment_id': seg['segment_id']})
  cols = ['aadt_source', 'aadt_direction', 'route_id', 'point_share', 'match_feet', 'match_angle', 'other_route_share']
  hits = pd.concat(found) if found else pd.DataFrame()
  hits = hits[hits['angle'] <= max_angle] if len(hits) else hits
  if not len(hits):
    return out.assign(**{c: np.nan for c in cols})
  nearest = hits.sort_values('feet').drop_duplicates('pt')
  routes = hits.groupby('pt')['route_id'].nunique()
  nearest = nearest.assign(contested=nearest['pt'].map(routes) > 1)
  votes = nearest.groupby(['seg', 'route_id']).agg(n=('pt', 'size'), feet=('feet', 'median')).reset_index()
  winner = votes.sort_values(['n', 'feet'], ascending=[False, True]).drop_duplicates('seg')[['seg', 'route_id']]
  won = nearest.merge(winner, on=['seg', 'route_id']).groupby('seg')
  res = won.agg(
    aadt_source=('aadt', 'mean'),
    route_id=('route_id', 'first'),
    n=('pt', 'size'),
    match_feet=('feet', 'median'),
    match_angle=('angle', 'median'),
    two_way=('facility_type', lambda f: (f == TWO_WAY).mean() > 0.5),
  )
  res['point_share'] = res['n'] / points
  res['other_route_share'] = nearest.groupby('seg')['contested'].sum() / points
  split = res['two_way'].to_numpy() & seg['oneway'].to_numpy(dtype=bool)[res.index]
  res['aadt_direction'] = res['aadt_source'] * np.where(split, 0.5, 1.0)
  return out.join(res[cols])


def add_match_grade(matches: pd.DataFrame) -> pd.Series:
  """A: at least 4 of 5 points agree and no other route is near. B: at least 3 of 5 agree. C: fewer. none: no match."""
  a = (matches['point_share'] >= 0.8) & (matches['other_route_share'] == 0)
  b = matches['point_share'] >= 0.6
  return pd.Series(np.select([matches['aadt_source'].isna(), a, b], ['none', 'A', 'B'], 'C'), index=matches.index, name='grade')


def attach_counts(counts: gpd.GeoDataFrame, segments: gpd.GeoDataFrame, route: str = 'route_number', max_feet: float = 150) -> pd.DataFrame:
  """Put each count location on the nearest segment with the same route number.

  Both tables need the route number in the column named by route, as text without letters ('405').
  Returns one row per count: segment_id and count_feet, empty when no segment of that route is close enough.
  """
  crs = segments.estimate_utm_crs()
  c = counts.reset_index(drop=True).to_crs(crs)
  s = segments[segments[route].notna()].reset_index(drop=True).to_crs(crs)
  p, k = s.sindex.query(c.geometry.to_numpy(), predicate='dwithin', distance=max_feet * FEET)
  pairs = pd.DataFrame({'count': p, 'segment_id': s['segment_id'].to_numpy()[k], 'count_feet': shapely.distance(c.geometry.to_numpy()[p], s.geometry.to_numpy()[k]) / FEET})
  pairs = pairs[c[route].to_numpy()[p] == s[route].to_numpy()[k]]
  return pairs.sort_values('count_feet').drop_duplicates('count').set_index('count').reindex(range(len(c))).reset_index(drop=True)


def vehicle_miles(aadt: pd.Series, geometry: gpd.GeoSeries) -> pd.Series:
  """Vehicle-miles on an average day: AADT times the length in miles."""
  return aadt * geometry.to_crs(geometry.estimate_utm_crs()).length / MILE


def repeated_values(sections: pd.DataFrame, min_miles: float = 10) -> pd.DataFrame:
  """AADT values that cover many freeway miles on more than one route: a sign of a filled-in number, not a count."""
  f = sections[(sections['f_system'] <= 2) & (sections['facility_type'] != RAMP)]
  f = f.assign(miles=f['end_point'] - f['begin_point'])
  out = f.groupby('aadt').agg(miles=('miles', 'sum'), routes=('route_id', 'nunique')).reset_index()
  return out[(out['miles'] >= min_miles) & (out['routes'] > 1)].sort_values('miles', ascending=False).reset_index(drop=True)


def aadt_from_counts(sections: gpd.GeoDataFrame, counts: gpd.GeoDataFrame, max_feet: float = 300) -> pd.Series:
  """AADT for state highway sections from the count locations before and after them on the same route.

  sections needs route_number, begin_point and end_point (the position along the route); counts needs
  route_number, back_aadt and ahead_aadt. Between two locations the AADT is the mean of the ahead value of the
  first and the back value of the second. Empty for sections without a count location on their route.
  """
  crs = sections.estimate_utm_crs()
  sec, cnt = sections.to_crs(crs), counts.to_crs(crs)
  out = pd.Series(np.nan, index=sections.index)
  for route, c in cnt.groupby('route_number'):
    s = sec[(sec['route_number'] == route) & (sec['facility_type'] != RAMP)]
    if s.empty:
      continue
    near, feet = s.sindex.nearest(c.geometry.to_numpy(), return_all=False, return_distance=True)
    keep = feet <= max_feet * FEET
    hit, c = s.iloc[near[1][keep]], c.iloc[near[0][keep]]
    if c.empty:
      continue
    along = shapely.line_locate_point(hit.geometry.to_numpy(), c.geometry.to_numpy(), normalized=True)
    pos = hit['begin_point'].to_numpy() + along * (hit['end_point'] - hit['begin_point']).to_numpy()
    c = c.assign(pos=pos.round(2)).groupby('pos')[['back_aadt', 'ahead_aadt']].mean().sort_index()
    i = np.searchsorted(c.index.to_numpy(), ((s['begin_point'] + s['end_point']) / 2).to_numpy())
    ahead = np.r_[np.nan, c['ahead_aadt'].to_numpy()][i]
    back = np.r_[c['back_aadt'].to_numpy(), np.nan][i]
    both = np.c_[ahead, back]
    known = ~np.isnan(both)
    out[s.index] = np.divide(np.where(known, both, 0).sum(axis=1), known.sum(axis=1), out=np.full(len(s), np.nan), where=known.any(axis=1))
  return out
