import requests
from django.conf import settings
import numpy as np
from scipy.spatial import cKDTree
from .models import Station
import hashlib
from django.core.cache import cache

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
HEADERS = {"User-Agent": "fuel-route-assessment/1.0 (rehmaan.dev@gmail.com)"}


class LocationNotFound(Exception):
    """Raised when a location name cannot be geocoded inside the USA."""

def geocode_location(name):
    """Convert a place name like 'Dallas, TX' into (lat, lon). Results are cached."""
    # Same place typed slightly differently ("dallas, tx " vs "Dallas, TX") shares one cache entry
    key = "geo:" + hashlib.md5(name.strip().lower().encode()).hexdigest()
    cached = cache.get(key)
    if cached is not None:
        return cached

    resp = requests.get(
        NOMINATIM_URL,
        params={"q": name, "format": "json", "limit": 1, "countrycodes": "us"},
        headers=HEADERS,
        timeout=15,
    )
    resp.raise_for_status()
    results = resp.json()
    if not results:
        raise LocationNotFound(f"Could not find '{name}' in the USA")

    point = (float(results[0]["lat"]), float(results[0]["lon"]))
    cache.set(key, point, timeout=60 * 60 * 24)  # remember for 24 hours
    return point
def get_route(start, end):
    """
    Call OpenRouteService ONCE and return the route. Results are cached,
    so asking for the same route again makes zero external calls.
    start / end are (lat, lon) tuples.
    Returns (coords, distance_miles) where coords is a list of (lat, lon).
    """
    key = f"route:{start[0]:.4f},{start[1]:.4f}:{end[0]:.4f},{end[1]:.4f}"
    cached = cache.get(key)
    if cached is not None:
        return cached

    url = f"{settings.ORS_BASE_URL}/v2/directions/driving-car/geojson"
    resp = requests.post(
        url,
        # ORS expects [lon, lat], the opposite of our (lat, lon)
        json={"coordinates": [[start[1], start[0]], [end[1], end[0]]]},
        headers={"Authorization": settings.ORS_API_KEY},
        timeout=30,
    )
    resp.raise_for_status()
    feature = resp.json()["features"][0]

    # Convert ORS [lon, lat] points back to (lat, lon)
    coords = [(lat, lon) for lon, lat in feature["geometry"]["coordinates"]]
    distance_miles = feature["properties"]["summary"]["distance"] / 1609.34

    result = (coords, distance_miles)
    cache.set(key, result, timeout=60 * 60 * 24)  # remember for 24 hours
    return result
EARTH_RADIUS_MILES = 3958.8


def haversine_miles(lat1, lon1, lat2, lon2):
    """Straight-line distance in miles between points on the Earth (works on numpy arrays)."""
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = (
        np.sin((lat2 - lat1) / 2) ** 2
        + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(a))


def add_mile_markers(coords):
    """
    Turn a list of (lat, lon) points into three numpy arrays:
    lats, lons, and cum_miles (miles travelled from the start up to each point).
    """
    arr = np.array(coords)
    lats, lons = arr[:, 0], arr[:, 1]
    segments = haversine_miles(lats[:-1], lons[:-1], lats[1:], lons[1:])
    cum_miles = np.concatenate(([0.0], np.cumsum(segments)))
    return lats, lons, cum_miles

def to_xyz(lats, lons):
    """Convert lat/lon arrays to 3D points on a sphere (in miles) so distances are accurate everywhere."""
    lat, lon = np.radians(lats), np.radians(lons)
    return EARTH_RADIUS_MILES * np.column_stack(
        (np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat))
    )


def find_stations_near_route(lats, lons, cum_miles):
    """
    Return stations within STATION_MAX_OFFSET_MILES of the route, sorted by
    their position along the route. Each item has the station, its price,
    how far along the route it is (route_mile) and how far off the route it is.
    """
    stations = list(Station.objects.filter(lat__isnull=False))
    if not stations:
        return []

    st_lats = np.array([s.lat for s in stations])
    st_lons = np.array([s.lon for s in stations])

    # Build a KD-tree of route points, then find each station's nearest route point
    tree = cKDTree(to_xyz(lats, lons))
    dists, idxs = tree.query(
        to_xyz(st_lats, st_lons), distance_upper_bound=settings.STATION_MAX_OFFSET_MILES
    )

    nearby = []
    for station, dist, idx in zip(stations, dists, idxs):
        if np.isfinite(dist):  # inf means "no route point within the limit"
            nearby.append(
                {
                    "station": station,
                    "price": float(station.price),
                    "route_mile": float(cum_miles[idx]),
                    "offset_miles": float(dist),
                }
            )
    nearby.sort(key=lambda s: s["route_mile"])
    return nearby

class NoReachableStation(Exception):
    """Raised when the route has a gap longer than the vehicle's range."""


def plan_fuel_stops(nearby, total_miles):
    """
    Pick the cheapest fuel stops along the route.
    `nearby` is the sorted list from find_stations_near_route().
    Returns (stops, total_cost).
    """
    rng = settings.VEHICLE_RANGE_MILES
    mpg = settings.VEHICLE_MPG
    if not nearby:
        raise NoReachableStation("No fuel stations found near this route")

    # Virtual start (tank is empty, first fill uses the first station's price)
    # and a virtual destination (price 0, so we only buy just enough to arrive)
    nodes = (
        [{"station": None, "price": float("inf"), "route_mile": 0.0}]
        + nearby
        + [{"station": None, "price": 0.0, "route_mile": total_miles}]
    )
    last = len(nodes) - 1

    i = 0
    fuel = nodes[1]["route_mile"]  # how many miles of range are in the tank right now
    stops, total_cost = [], 0.0

    while i < last:
        cur = nodes[i]

        # Every node we can reach from here on a full tank
        reachable = []
        j = i + 1
        while j <= last and nodes[j]["route_mile"] - cur["route_mile"] <= rng:
            reachable.append(j)
            j += 1
        if not reachable:
            raise NoReachableStation(
                f"No fuel station within {rng} miles after mile {cur['route_mile']:.0f}"
            )

        # Nearest station that is cheaper than the current one
        cheaper = next((j for j in reachable if nodes[j]["price"] < cur["price"]), None)

        if cheaper is not None:
            nxt = cheaper
            # Buy only enough to reach the cheaper station
            target_fuel = nodes[nxt]["route_mile"] - cur["route_mile"]
        else:
            # Nothing cheaper ahead: fill up here, then go to the cheapest reachable station
            nxt = min(reachable, key=lambda k: nodes[k]["price"])
            target_fuel = rng

        buy_miles = max(0.0, target_fuel - fuel)
        if buy_miles > 0:
            gallons = buy_miles / mpg
            cost = gallons * cur["price"]
            total_cost += cost
            fuel += buy_miles
            if cur["station"] is not None:  # the virtual start is not a real stop
                s = cur["station"]
                stops.append(
                    {
                        "name": s.name,
                        "address": s.address,
                        "city": s.city,
                        "state": s.state,
                        "lat": s.lat,
                        "lon": s.lon,
                        "price_per_gallon": cur["price"],
                        "route_mile": round(cur["route_mile"], 1),
                        "gallons": round(gallons, 2),
                        "cost": round(cost, 2),
                    }
                )

        # Drive to the next node
        fuel -= nodes[nxt]["route_mile"] - cur["route_mile"]
        i = nxt

    return stops, round(total_cost, 2)