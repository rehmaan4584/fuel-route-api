import pandas as pd
from django.core.management.base import BaseCommand

from routing.models import Station

# Canadian province codes (the assessment is USA only)
CANADA = {"AB", "BC", "MB", "NB", "NS", "ON", "QC", "SK", "YT"}


class Command(BaseCommand):
    help = "Load fuel stations from data/fuel_prices.csv"

    def handle(self, *args, **options):
        df = pd.read_csv("data/fuel_prices.csv")

        # Drop Canadian stations
        df = df[~df["State"].isin(CANADA)]

        # Some stations appear multiple times with different prices,
        # so keep only the cheapest row per station ID
        df = df.sort_values("Retail Price").drop_duplicates(
            "OPIS Truckstop ID", keep="first"
        )

        # Clear old data so re-running the command doesn't create duplicates
        Station.objects.all().delete()

        stations = [
            Station(
                opis_id=row["OPIS Truckstop ID"],
                name=row["Truckstop Name"].strip(),
                address=row["Address"].strip(),
                city=row["City"].strip(),
                state=row["State"],
                price=round(row["Retail Price"], 3),
            )
            for row in df.to_dict("records")
        ]

        # Insert all rows in a single query (much faster than saving one by one)
        Station.objects.bulk_create(stations)

        self.stdout.write(self.style.SUCCESS(f"Loaded {len(stations)} stations"))