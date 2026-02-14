import requests
from typing import List, Dict, Tuple
from geopy.distance import geodesic
from router.models import FuelStation
from django.core.cache import cache


class FuelService:
    """All fuel logic. Zero CSV loading. Database only."""

    def geocode_location(self, location: str) -> Tuple[float, float]:
        """
        Geocode a location string. 
        Checks Memory Cache first to avoid external API calls.
        Called only for start and end.
        """
        # 2. Create a safe cache key (e.g., "geo_new_york_ny")
        cache_key = f"geo_{location.strip().lower().replace(' ', '_')}"
        
        # 3. Try to get from cache
        cached_coords = cache.get(cache_key)
        if cached_coords:
            return cached_coords

        url = "https://nominatim.openstreetmap.org/search"
        params = {"q": location + ", USA", "format": "json", "limit": 1}
        headers = {"User-Agent": "FuelRouteAPI/1.0"}

        response = requests.get(url, params=params, headers=headers, timeout=10)
        data = response.json()

        if not data:
            raise ValueError(f"Could not geocode location: {location}")

        return float(data[0]["lat"]), float(data[0]["lon"])

    def get_route(
        self, start_coords: Tuple[float, float], end_coords: Tuple[float, float]
    ) -> Dict:
        """Get route from OSRM. ONE single API call."""
        url = (
            f"http://router.project-osrm.org/route/v1/driving/"
            f"{start_coords[1]},{start_coords[0]};"
            f"{end_coords[1]},{end_coords[0]}"
        )
        params = {
            "overview": "full",
            "geometries": "geojson",
            "steps": "false",
            "alternatives": "false",
        }

        response = requests.get(url, params=params, timeout=30)
        data = response.json()

        if data["code"] != "Ok":
            raise ValueError("Could not calculate route")

        return data["routes"][0]

    def find_cheapest_station_in_range(
        self,
        route_coords: List[Tuple[float, float]],
        search_start_idx: int,
        search_end_idx: int,
        max_distance_miles: float = 30,
    ) -> Dict:
        """
        Search along a SEGMENT of the route for the cheapest station.
        Instead of checking one point, we sample multiple points along
        the segment and find the overall cheapest station near any of them.
        """
        best_station = None
        sample_count = min(5, search_end_idx - search_start_idx)

        if sample_count <= 0:
            sample_count = 1

        checked_stations = {}  # Avoid duplicates by opis_id

        step = max(1, (search_end_idx - search_start_idx) // sample_count)

        for i in range(search_start_idx, search_end_idx, step):
            idx = min(i, len(route_coords) - 1)
            lat, lon = route_coords[idx]

            radius_degrees = max_distance_miles / 69.0

            candidates = FuelStation.objects.filter(
                latitude__range=(lat - radius_degrees, lat + radius_degrees),
                longitude__range=(lon - radius_degrees, lon + radius_degrees),
            ).order_by("retail_price")[:20]

            point = (lat, lon)

            for station in candidates:
                if station.opis_id in checked_stations:
                    continue

                dist = geodesic(point, (station.latitude, station.longitude)).miles

                if dist <= max_distance_miles:
                    station_data = {
                        "opis_id": station.opis_id,
                        "name": station.name,
                        "city": station.city,
                        "state": station.state,
                        "price": station.retail_price,
                        "lat": station.latitude,
                        "lon": station.longitude,
                        "distance_from_route": round(dist, 2),
                    }
                    checked_stations[station.opis_id] = station_data

                    if (
                        best_station is None
                        or station.retail_price < best_station["price"]
                    ):
                        best_station = station_data

        return best_station

    def calculate_fuel_stops(
        self,
        route_coords: List[Tuple[float, float]],
        total_distance_miles: float,
        max_range_miles: float = 500,
        mpg: float = 10,
    ) -> Dict:
        """Calculate optimal fuel stops. ALL database, ZERO external API calls."""
        fuel_stops = []
        stop_interval = max_range_miles * 0.85  # Refuel before empty

        num_stops = int(total_distance_miles / stop_interval)

        if num_stops == 0:
            gallons_needed = total_distance_miles / mpg
            return {
                "fuel_stops": [],
                "total_cost": 0,
                "total_gallons": round(gallons_needed, 2),
            }

        total_coords = len(route_coords)

        for i in range(1, num_stops + 1):
            stop_distance = i * stop_interval

            # Search from 80% to 95% of range in this leg
            window_start = int(
                (stop_distance - stop_interval * 0.2)
                / total_distance_miles
                * (total_coords - 1)
            )
            window_end = int(
                (stop_distance + stop_interval * 0.05)
                / total_distance_miles
                * (total_coords - 1)
            )

            window_start = max(0, window_start)
            window_end = min(total_coords - 1, window_end)

            station = self.find_cheapest_station_in_range(
                route_coords, window_start, window_end
            )

            if station:
                gallons = stop_interval / mpg

                fuel_stops.append(
                    {
                        "sequence": i,
                        "station_name": station["name"],
                        "city": station["city"],
                        "state": station["state"],
                        "latitude": station["lat"],
                        "longitude": station["lon"],
                        "price_per_gallon": station["price"],
                        "gallons_filled": round(gallons, 2),
                        "cost": round(gallons * station["price"], 2),
                        "distance_from_start_miles": round(stop_distance, 2),
                    }
                )

        # Final leg
        remaining_distance = total_distance_miles - (num_stops * stop_interval)
        final_gallons = remaining_distance / mpg

        total_cost = sum(stop["cost"] for stop in fuel_stops)
        total_gallons = (
            sum(stop["gallons_filled"] for stop in fuel_stops) + final_gallons
        )

        if fuel_stops:
            total_cost += final_gallons * fuel_stops[-1]["price_per_gallon"]

        return {
            "fuel_stops": fuel_stops,
            "total_cost": round(total_cost, 2),
            "total_gallons": round(total_gallons, 2),
        }


class RouteOptimizer:
    """Main optimizer. Exactly 3 external API calls total."""

    def __init__(self):
        self.fuel_service = FuelService()

    def optimize_route(self, start: str, end: str) -> Dict:
        """Full optimization pipeline."""

        from urllib.parse import quote

        # EXTERNAL CALL 1: Geocode start
        start_coords = self.fuel_service.geocode_location(start)

        # EXTERNAL CALL 2: Geocode end
        end_coords = self.fuel_service.geocode_location(end)

        # EXTERNAL CALL 3: Get route
        route = self.fuel_service.get_route(start_coords, end_coords)

        # === Everything below: LOCAL computation only ===

        distance_miles = route["distance"] * 0.000621371
        duration_hours = route["duration"] / 3600
        geometry = route["geometry"]["coordinates"]

        # Convert (lon, lat) -> (lat, lon) for geopy
        route_coords = [(coord[1], coord[0]) for coord in geometry]

        # Calculate fuel stops from DATABASE
        fuel_data = self.fuel_service.calculate_fuel_stops(route_coords, distance_miles)

        # Build map URL so the response includes a VIEWABLE map
        map_url = f"http://localhost:8000/api/route/map/?start={quote(start)}&end={quote(end)}"

        return {
            "route": {
                "start": start,
                "start_coordinates": {
                    "lat": start_coords[0],
                    "lon": start_coords[1],
                },
                "end": end,
                "end_coordinates": {
                    "lat": end_coords[0],
                    "lon": end_coords[1],
                },
                "distance_miles": round(distance_miles, 2),
                "duration_hours": round(duration_hours, 2),
            },
            "fuel_stops": fuel_data["fuel_stops"],
            "fuel_summary": {
                "total_fuel_cost_usd": fuel_data["total_cost"],
                "total_gallons_used": fuel_data["total_gallons"],
                "number_of_stops": len(fuel_data["fuel_stops"]),
                "vehicle_mpg": 10,
                "vehicle_max_range_miles": 500,
            },
            "map_url": map_url,
            "route_geometry": geometry,
        }

