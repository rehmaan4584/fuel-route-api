# Fuel Route API

A Django REST API that takes a start and finish location in the USA and returns:

- the driving route (GeoJSON) and a simple map page,
- the cheapest places to fuel up along the way (vehicle range: 500 miles),
- the total money spent on fuel (10 miles per gallon).

Built with Django 6.1 + Django REST Framework. Routing by OpenRouteService (free).

## Setup

```bash
git clone https://github.com/rehmaan4584/fuel-route-api.git
cd fuel-route-api
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

cp .env.example .env        # then put your free OpenRouteService key in .env
python manage.py migrate
python manage.py loaddata data/stations.json   # fuel stations, already geocoded
python manage.py runserver
```

Get a free key at https://openrouteservice.org (Dashboard -> Request a token).

Open http://127.0.0.1:8000/ for the map page, or call the API directly.

## API

`POST /api/route/`

```bash
curl -X POST http://127.0.0.1:8000/api/route/ \
  -H "Content-Type: application/json" \
  -d '{"start": "New York, NY", "finish": "Los Angeles, CA"}'
```

Response (shortened):

```json
{
  "distance_miles": 2790.2,
  "total_gallons": 279.0,
  "total_fuel_cost": 846.92,
  "fuel_stops": [
    {
      "name": "COLUMBIA TRUCK STOP",
      "city": "Columbia",
      "state": "NJ",
      "lat": 40.93,
      "lon": -75.09,
      "price_per_gallon": 3.079,
      "route_mile": 67.0,
      "gallons": 32.38,
      "cost": 99.69
    }
  ],
  "route": { "type": "LineString", "coordinates": [[-74.0, 40.7], "..."] }
}
```

A ready-made Postman collection is in `postman/` (Import it in Postman and press Send).

Errors: `400` for an unknown place or missing field, `422` if the route has a gap
longer than the vehicle range, `502` if the routing service is down.

## How it works

1. The start and finish names are geocoded (Nominatim, cached).
2. **One** call to OpenRouteService returns the whole route.
3. Fuel stations within 10 miles of the route are found with a KD-tree (scipy).
4. A greedy algorithm picks the stops: at each station, if a cheaper station is
   reachable within 500 miles, buy just enough fuel to get there; otherwise fill
   the tank and continue to the cheapest reachable station.
5. Cost = gallons bought at each stop x that stop's price.

## Design decisions

- **Few external calls.** The fuel CSV has no coordinates, so stations were geocoded
  once offline (`geocode_stations` command) and stored in the database. At request
  time the only external calls are geocoding (cached) and **one** routing call
  (also cached). A repeated request makes zero external calls.
- **Fast.** Station search takes ~0.1 s and the stop planning under 1 ms. A repeated
  route responds in ~0.13 s.
- **Data cleaning** (`load_stations` command): Canadian rows removed; stations that
  appear several times keep their cheapest price.
- **Station position** is the centre of its city, not the exact address, so a
  10 mile margin around the route is used.

## Assumptions

- The car starts with just enough fuel to reach the first station on the route,
  and every dollar is spent at a listed stop.
- Fuel is bought at the listed retail price; partial fill-ups are allowed.

## Rebuilding the data (optional)

```bash
python manage.py load_stations       # CSV -> database
python manage.py geocode_stations    # ~65 min, resumable (Nominatim 1 req/sec)
python manage.py dumpdata routing.Station --indent 1 -o data/stations.json
```
