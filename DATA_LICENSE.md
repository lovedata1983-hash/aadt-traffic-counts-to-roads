# Data licenses

The code in this repository is under the Apache License 2.0 (see `LICENSE`). The tables in `results/` are computed from:

- **HPMS 2024 and 2023**: Highway Performance Monitoring System, Federal Highway Administration, read from the public services `HPMS_FULL_CA_2024` and `HPMS_FULL_CA_2023`. US government data. The volumes are prepared by the state (Caltrans for California).
- **Traffic Volumes AADT**: count locations on state highways, California Department of Transportation (Caltrans). Copyright State of California. Check Caltrans' terms before you redistribute the points.
- **California Public Road Data 2019, 2022, 2023 and 2024**: Caltrans, county totals from Table 6.
- **Road lines**: OpenStreetMap, (c) OpenStreetMap contributors, Open Database License 1.0, read from the sample file in [road-network-geoparquet](https://github.com/lovedata1983-hash/road-network-geoparquet).

Downloads go to `data/raw/` and the matched road file to `data/out/`. Neither is part of this repository. The matched road file is a derivative of OpenStreetMap: share it under the ODbL.
