from __future__ import annotations

# Country centroid markers used by the world map. Keep in sync with SOURCE_COUNTRY in db.py.
COUNTRIES: dict[str, dict[str, object]] = {
    "US": {"name": "美国", "lat": 39.0, "lon": -98.0},
    "CN": {"name": "中国", "lat": 35.0, "lon": 104.0},
    "GB": {"name": "英国", "lat": 54.0, "lon": -2.0},
    "DE": {"name": "德国", "lat": 51.0, "lon": 10.0},
    "BE": {"name": "比利时", "lat": 50.5, "lon": 4.5},
    "SG": {"name": "新加坡", "lat": 1.35, "lon": 103.8},
    "IN": {"name": "印度", "lat": 22.0, "lon": 79.0},
}
