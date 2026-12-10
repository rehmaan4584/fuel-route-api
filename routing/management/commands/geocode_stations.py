import time

import requests
from django.core.management.base import BaseCommand

from routing.models import Station

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"

# Nominatim requires a User-Agent that identifies your app
HEADERS = {"User-Agent": "fuel-route-assessment/1.0 (rehmaan.dev@gmail.com)"}


class Command(BaseCommand):
    help = "Geocode stations by city + state using Nominatim (resumable)"

    def handle(self, *args, **options):
        # Only cities that still have no coordinates, so re-running resumes
        # from where the previous run stopped
        cities = list(
            Station.objects.filter(lat__isnull=True)
            .values_list("city", "state")
            .distinct()
        )
        total = len(cities)
        self.stdout.write(f"{total} cities to geocode")

        for i, (city, state) in enumerate(cities, start=1):
            try:
                resp = requests.get(
                    NOMINATIM_URL,
                    params={
                        "q": f"{city}, {state}, USA",
                        "format": "json",
                        "limit": 1,
                        "countrycodes": "us",
                    },
                    headers=HEADERS,
                    timeout=15,
                )
                results = resp.json()
            except (requests.RequestException, ValueError) as exc:
                self.stdout.write(self.style.WARNING(f"[{i}/{total}] {city}, {state}: {exc}"))
                time.sleep(2)
                continue

            if results:
                lat = float(results[0]["lat"])
                lon = float(results[0]["lon"])
                # Every station in this city gets the same coordinates
                Station.objects.filter(city=city, state=state).update(lat=lat, lon=lon)
                self.stdout.write(f"[{i}/{total}] {city}, {state} -> {lat:.4f}, {lon:.4f}")
            else:
                self.stdout.write(self.style.WARNING(f"[{i}/{total}] {city}, {state}: not found"))

            # Nominatim's usage policy: max 1 request per second
            time.sleep(1.1)

        self.stdout.write(self.style.SUCCESS("Done"))