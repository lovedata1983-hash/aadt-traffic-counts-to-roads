"""Readers for public US traffic volumes: HPMS road sections (FHWA) and Caltrans count locations."""

from __future__ import annotations

import pathlib
import time

import geopandas as gpd
import pandas as pd
import requests

HPMS_URL = 'https://geo.dot.gov/server/rest/services/Hosted/HPMS_FULL_{state}_{year}/FeatureServer/0/query'
CALTRANS_URL = 'https://caltrans-gis.dot.ca.gov/arcgis/rest/services/CHhighway/Traffic_AADT/FeatureServer/0/query'
HEADERS = {'User-Agent': 'aadt-to-roads/0.1'}
HPMS_FIELDS = 'objectid,route_id,routenumber,routename,begin_point,end_point,f_system,facility_type,ownership,through_lanes,aadt,speed_limit,county_id'
ONE_WAY, TWO_WAY, RAMP = 1, 2, 4  # HPMS facility_type


def _post(url: str, data: dict, tries: int = 4) -> dict:
  for attempt in range(tries):
    try:
      r = requests.post(url, data=data, headers=HEADERS, timeout=300)
      r.raise_for_status()
      body = r.json()
      if 'error' in body:
        raise ValueError(body['error'])
      return body
    except (requests.RequestException, ValueError):
      if attempt == tries - 1:
        raise
      time.sleep(5 * (attempt + 1))
  raise RuntimeError('not reached')


def _download(url: str, where: str, fields: str, path: pathlib.Path) -> gpd.GeoDataFrame:
  """All features of an ArcGIS layer, in pages of 1,000 ids (offset paging is slow on these servers)."""
  if not path.exists():
    path.parent.mkdir(parents=True, exist_ok=True)
    ids = sorted(_post(url, {'where': where, 'returnIdsOnly': 'true', 'f': 'json'})['objectIds'])
    features = []
    for i in range(0, len(ids), 1000):
      features += _post(url, {'objectIds': ','.join(map(str, ids[i : i + 1000])), 'outFields': fields, 'outSR': 4326, 'f': 'geojson'})['features']
    gdf = gpd.GeoDataFrame.from_features(features, crs='EPSG:4326')
    gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty].to_parquet(path, compression='zstd')
  return gpd.read_parquet(path)


def load_hpms(state: str, county_fips: int, year: int = 2024, cache: str | pathlib.Path = 'data/raw') -> gpd.GeoDataFrame:
  """HPMS road sections with AADT for one county. aadt counts both directions unless facility_type is 1 (one-way) or 4 (ramp)."""
  path = pathlib.Path(cache) / f'hpms_{state.lower()}_{county_fips:03d}_{year}_sections.parquet'
  return _download(HPMS_URL.format(state=state.upper(), year=year), f'county_id={county_fips} AND aadt>0', HPMS_FIELDS, path)


def load_caltrans_counts(county: str, cache: str | pathlib.Path = 'data/raw') -> gpd.GeoDataFrame:
  """Caltrans AADT locations on state highways for one county code ('LA').

  Each location has the AADT of the road before it (back_aadt) and after it (ahead_aadt) in the direction of
  rising postmiles. Both count the two directions together.
  """
  gdf = _download(CALTRANS_URL, f"CNTY='{county}'", '*', pathlib.Path(cache) / f'caltrans_aadt_{county.lower()}.parquet')
  gdf.columns = [c.lower() for c in gdf.columns]
  for c in ('back_aadt', 'ahead_aadt'):
    gdf[c] = pd.to_numeric(gdf[c], errors='coerce')
  return gdf
