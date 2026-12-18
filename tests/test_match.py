import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import LineString, Point

from aadt_to_roads import aadt_from_counts, add_match_grade, attach_counts, match_aadt, repeated_values, vehicle_miles

CRS = 'EPSG:32611'  # meters, Los Angeles
X, Y = 380000, 3760000
MILE = 1609.344


def line(x1, y1, x2, y2):
  return LineString([(X + x1, Y + y1), (X + x2, Y + y2)])


def table(rows):
  return gpd.GeoDataFrame(rows, geometry='geometry', crs=CRS)


def sections():
  return table(
    [
      {'route_id': 'SHS_010._P', 'f_system': 1, 'facility_type': 2, 'aadt': 200000, 'geometry': line(0, 0, MILE, 0)},  # freeway, drawn once for both directions
      {'route_id': 'LA_LA_MAIN ST_P', 'f_system': 3, 'facility_type': 2, 'aadt': 30000, 'geometry': line(800, -500, 800, 500)},  # street under the freeway
      {'route_id': 'LA_LA_ONE WAY_P', 'f_system': 3, 'facility_type': 1, 'aadt': 9000, 'geometry': line(0, 300, MILE, 300)},
    ]
  )


def segments():
  return table(
    [
      {'segment_id': 1, 'highway': 'motorway', 'oneway': True, 'geometry': line(0, 12, MILE, 12)},
      {'segment_id': 2, 'highway': 'motorway', 'oneway': True, 'geometry': line(MILE, -12, 0, -12)},  # drawn the other way
      {'segment_id': 3, 'highway': 'primary', 'oneway': False, 'geometry': line(803, -20, 803, 20)},  # bridge over the freeway
      {'segment_id': 4, 'highway': 'primary', 'oneway': True, 'geometry': line(0, 304, MILE, 304)},
      {'segment_id': 5, 'highway': 'primary', 'oneway': False, 'geometry': line(0, 900, MILE, 900)},  # nothing near
    ]
  )


def test_two_carriageways_share_the_two_way_volume():
  m = match_aadt(segments(), sections()).set_index('segment_id')
  assert m.loc[[1, 2], 'aadt_source'].tolist() == [200000, 200000]
  assert m.loc[[1, 2], 'aadt_direction'].tolist() == [100000, 100000]


def test_vehicle_miles_are_kept():
  s = segments().iloc[:2]
  m = match_aadt(s, sections())
  assert vehicle_miles(m['aadt_direction'], s.geometry.reset_index(drop=True)).sum() == pytest.approx(200000, rel=0.001)


def test_one_way_section_is_not_halved():
  m = match_aadt(segments(), sections()).set_index('segment_id')
  assert m.loc[4, 'aadt_direction'] == 9000


def test_street_does_not_take_the_freeway_volume():
  m = match_aadt(segments(), sections()).set_index('segment_id')
  assert m.loc[3, 'aadt_source'] == 30000


def test_direction_check_rejects_crossing_roads():
  s = table([{'segment_id': 1, 'road_group': 'street', 'oneway': False, 'geometry': line(770, 100, 830, 100)}])  # crosses Main Street
  assert match_aadt(s, sections()).loc[0, 'aadt_source'] != 30000
  assert match_aadt(s, sections(), max_angle=90).loc[0, 'aadt_source'] == 30000


def test_no_match_stays_empty():
  m = match_aadt(segments(), sections())
  assert np.isnan(m.set_index('segment_id').loc[5, 'aadt_source'])
  assert add_match_grade(m).tolist() == ['A', 'A', 'A', 'A', 'none']


def test_unknown_road_class_is_an_error():
  s = table([{'segment_id': 1, 'highway': 'footway', 'oneway': False, 'geometry': line(0, 0, 10, 0)}])
  with pytest.raises(ValueError):
    match_aadt(s, sections())


def test_counts_go_to_the_road_with_the_same_number():
  s = table([{'segment_id': 1, 'route_number': '10', 'geometry': line(0, 10, 100, 10)}, {'segment_id': 2, 'route_number': '110', 'geometry': line(0, 1, 100, 1)}])
  c = table([{'route_number': '10', 'geometry': Point(X + 50, Y)}, {'route_number': '5', 'geometry': Point(X + 50, Y)}])
  out = attach_counts(c, s)
  assert out['segment_id'].tolist()[0] == 1
  assert pd.isna(out['segment_id'].tolist()[1])


def test_aadt_between_two_count_locations():
  parts = table(
    [{'route_number': '10', 'f_system': 1, 'facility_type': 2, 'begin_point': i, 'end_point': i + 1, 'geometry': line(i * MILE, 0, (i + 1) * MILE, 0)} for i in range(3)]
  )
  c = table(
    [
      {'route_number': '10', 'back_aadt': 90000, 'ahead_aadt': 100000, 'geometry': Point(X + MILE, Y + 5)},
      {'route_number': '10', 'back_aadt': 110000, 'ahead_aadt': 120000, 'geometry': Point(X + 2 * MILE, Y + 5)},
    ]
  )
  assert aadt_from_counts(parts, c).tolist() == [90000, 105000, 120000]


def test_repeated_values_need_two_routes():
  s = pd.DataFrame({'route_id': ['a', 'b', 'c'], 'f_system': 1, 'facility_type': 2, 'aadt': [142966, 142966, 99000], 'begin_point': 0, 'end_point': [8, 9, 30]})
  out = repeated_values(s)
  assert out['aadt'].tolist() == [142966]
  assert out['miles'].tolist() == [17]
