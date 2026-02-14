import os
import csv
import requests
import django
import time

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "fuel_route_api.settings")
django.setup()

from router.models import FuelStation


def geocode_city(city, state):
    url = "https://nominatim.openstreetmap.org/search"
    params = {"q": f"{city}, {state}, USA", "format": "json", "limit": 1}
    # Use a distinct User-Agent
    headers = {"User-Agent": "DjangoFuelApp/1.0"}

    try:
        r = requests.get(url, params=params, headers=headers, timeout=10)
        if r.status_code != 200:
            return None
        data = r.json()
        if data:
            return float(data[0]["lat"]), float(data[0]["lon"])
    except:
        pass
    return None


def run_import():
    csv_path = "data/fuel-prices-for-be-assessment.csv"

    # 1. Load CSV
    print("Reading CSV...")
    stations_raw = []
    with open(csv_path, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                stations_raw.append(
                    {
                        "id": row["OPIS Truckstop ID"],
                        "name": row["Truckstop Name"],
                        "address": row["Address"],
                        "city": row["City"].strip(),
                        "state": row["State"].strip(),
                        "price": float(row["Retail Price"]),
                    }
                )
            except:
                continue

    # 2. Get Unique Cities
    # We check DB to allow resuming if script stops
    existing_cities = set(FuelStation.objects.values_list("city", "state"))
    unique_cities = set((s["city"], s["state"]) for s in stations_raw)
    cities_todo = [c for c in unique_cities if c not in existing_cities]

    print(f"Total cities: {len(unique_cities)}")
    print(f"Already done: {len(existing_cities)}")
    print(f"Remaining: {len(cities_todo)}")

    if not cities_todo:
        print("All cities processed.")
        return

    # 3. Geocode One by One
    city_cache = {}
    print("Starting geocoding (this will take ~60 mins)... DO NOT STOP.")

    for i, (city, state) in enumerate(cities_todo):
        coords = geocode_city(city, state)
        if coords:
            city_cache[(city, state)] = coords

        # Progress every 20
        if i % 20 == 0:
            print(f"  Processed {i}/{len(cities_todo)}...")

        # CRITICAL 1 second delay
        time.sleep(1.1)

    # 4. Save
    print(f"Saving {len(city_cache)} new cities...")
    batch = []
    for s in stations_raw:
        key = (s["city"], s["state"])
        if key in city_cache:
            batch.append(
                FuelStation(
                    opis_id=s["id"],
                    name=s["name"],
                    address=s["address"],
                    city=s["city"],
                    state=s["state"],
                    retail_price=s["price"],
                    latitude=city_cache[key][0],
                    longitude=city_cache[key][1],
                )
            )

    FuelStation.objects.bulk_create(batch, ignore_conflicts=True)
    print(f"Done. Total in DB: {FuelStation.objects.count()}")


if __name__ == "__main__":
    run_import()
