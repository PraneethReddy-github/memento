"""Offline place names from the GeoNames city list (CC BY 4.0, via ``geonamescache``)."""

from __future__ import annotations

import threading
from functools import lru_cache

import numpy as np

_lock = threading.Lock()


@lru_cache(maxsize=1)
def _table() -> tuple[np.ndarray, list[tuple[str, str]], np.ndarray]:
    import geonamescache

    cache = geonamescache.GeonamesCache()
    countries = {code: c["name"] for code, c in cache.get_countries().items()}
    cities = list(cache.get_cities().values())
    lat = np.radians([c["latitude"] for c in cities])
    lon = np.radians([c["longitude"] for c in cities])
    unit = np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)], 1).astype(np.float32)
    names = [(c["name"], countries.get(c["countrycode"], c["countrycode"])) for c in cities]
    population = np.array([c.get("population") or 0 for c in cities], np.float32)
    return unit, names, population


def nearest_place(latitude: float, longitude: float, max_km: float = 60) -> tuple[str | None, str] | None:
    """``(city, country)`` for a coordinate. The city is None when the closest one is far away."""
    with _lock:
        unit, names, population = _table()
    lat, lon = np.radians(latitude), np.radians(longitude)
    point = np.array([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)], np.float32)
    distance = 6371 * np.arccos(np.clip(unit @ point, -1, 1))
    closest = int(distance.argmin())
    if distance[closest] > 400:
        return None
    if distance[closest] > max_km:
        return None, names[closest][1]
    # Prefer the well-known city over a suburb when both are about equally close.
    near = np.flatnonzero(distance <= distance[closest] + 6)
    best = near[int((population[near] / (1 + distance[near])).argmax())]
    return names[best]
