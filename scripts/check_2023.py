"""Second opinion on the repeated 2024 value: the AADT that HPMS 2023 has on the same stretches.

  python scripts/check_2023.py

The 2023 service has other field names and no usable county code, so the stretch is picked by route and position.
"""

import pathlib

import pandas as pd

from aadt_to_roads.sources import HPMS_URL, _post

ROOT = pathlib.Path(__file__).resolve().parents[1]
STRETCHES = {'405': ('SHS_405._P', 23.9502, 72.4181), '605': ('SHS_605._P', 2.0597, 27.9655), '710': ('SHS_710._P', 3.4772, 23.0684)}
rows = []
for route, (route_id, start, end) in STRETCHES.items():
  where = f"routeid='{route_id}' AND beginpoint>={start - 0.01} AND endpoint<={end + 0.01} AND aadt>0"
  url = HPMS_URL.format(state='CA', year=2023)
  ids = _post(url, {'where': where, 'returnIdsOnly': 'true', 'f': 'json'})['objectIds']
  got = []
  for i in range(0, len(ids), 1000):
    got += _post(url, {'objectIds': ','.join(map(str, ids[i : i + 1000])), 'outFields': 'aadt,beginpoint,endpoint', 'returnGeometry': 'false', 'f': 'json'})['features']
  d = pd.DataFrame([f['attributes'] for f in got])
  d['miles'] = d['endpoint'] - d['beginpoint']
  rows.append(
    {
      'route': route,
      'miles_2023': d['miles'].sum(),
      'different_values_2023': d['aadt'].nunique(),
      'mean_aadt_2023': (d['aadt'] * d['miles']).sum() / d['miles'].sum(),
      'lowest_2023': d['aadt'].min(),
      'highest_2023': d['aadt'].max(),
    }
  )
out = pd.DataFrame(rows).round(2)
out.to_csv(ROOT / 'results/la_2023_values.csv', index=False)
print(out.to_string(index=False))
