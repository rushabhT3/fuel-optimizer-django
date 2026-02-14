from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from django.http import HttpResponse
from django.core.cache import cache
from .services import RouteOptimizer
import hashlib


def _cache_key(start: str, end: str) -> str:
    """Generate a consistent cache key from start and end."""
    raw = f"{start.strip().lower()}|{end.strip().lower()}"
    return f"route_{hashlib.md5(raw.encode()).hexdigest()}"


class OptimalRouteView(APIView):
    """Main API endpoint."""

    def post(self, request):
        start = request.data.get("start")
        end = request.data.get("end")

        if not start or not end:
            return Response(
                {"error": "Both 'start' and 'end' are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            key = _cache_key(start, end)
            result = cache.get(key)

            if not result:
                result = RouteOptimizer().optimize_route(start, end)
                # Cache for 1 hour (3600 seconds)
                cache.set(key, result, 3600)

            # Add map link to response
            result["map_url"] = (
                f"http://localhost:8000/api/route/map/?start={start}&end={end}"
            )

            return Response(result, status=status.HTTP_200_OK)

        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return Response(
                {"error": f"Server error: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    def get(self, request):
        start = request.query_params.get("start")
        end = request.query_params.get("end")

        if not start or not end:
            return Response(
                {
                    "message": "Fuel Route Optimizer API",
                    "usage": {
                        "POST": "/api/route/optimize/",
                        "body": {"start": "City, ST", "end": "City, ST"},
                        "GET": "/api/route/optimize/?start=Chicago,IL&end=Miami,FL",
                    },
                }
            )

        try:
            key = _cache_key(start, end)
            result = cache.get(key)

            if not result:
                result = RouteOptimizer().optimize_route(start, end)
                cache.set(key, result, 3600)

            result["map_url"] = f"/api/route/map/?start={start}&end={end}"

            return Response(result, status=status.HTTP_200_OK)

        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return Response(
                {"error": f"Server error: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class RouteMapView(APIView):
    """Returns HTML map. Uses cached data — NO extra API calls."""

    def get(self, request):
        start = request.query_params.get("start")
        end = request.query_params.get("end")

        if not start or not end:
            return HttpResponse(
                "<h3>Usage: /api/route/map/?start=Chicago,IL&end=Miami,FL</h3>",
                content_type="text/html",
            )

        try:
            key = _cache_key(start, end)
            result = cache.get(key)

            if not result:
                result = RouteOptimizer().optimize_route(start, end)
                cache.set(key, result, 3600)

            html = self._render_map(result)
            return HttpResponse(html, content_type="text/html")

        except Exception as e:
            return HttpResponse(f"<h3>Error: {str(e)}</h3>", content_type="text/html")

    def _render_map(self, data: dict) -> str:
        """Generate full HTML page with Leaflet map."""
        route = data["route"]
        fuel_stops = data["fuel_stops"]
        geometry = data["route_geometry"]
        summary = data["fuel_summary"]

        route_points = [[coord[1], coord[0]] for coord in geometry]

        markers_js = ""
        for stop in fuel_stops:
            popup = (
                f"<b>{stop['station_name']}</b><br>"
                f"{stop['city']}, {stop['state']}<br>"
                f"Price: ${stop['price_per_gallon']}/gal<br>"
                f"Gallons: {stop['gallons_filled']}<br>"
                f"Cost: ${stop['cost']}<br>"
                f"Distance from start: {stop['distance_from_start_miles']} mi"
            )
            markers_js += (
                f"L.marker([{stop['latitude']}, {stop['longitude']}], "
                f"{{icon: gasIcon}})"
                f".addTo(map).bindPopup('{popup}');\n"
            )

        start_lat = route["start_coordinates"]["lat"]
        start_lon = route["start_coordinates"]["lon"]
        end_lat = route["end_coordinates"]["lat"]
        end_lon = route["end_coordinates"]["lon"]

        html = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <title>Fuel Route: {route['start']} to {route['end']}</title>
            <meta charset="utf-8" />
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
            <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
            <style>
                body {{ margin: 0; padding: 0; font-family: Arial, sans-serif; }}
                #map {{ height: 70vh; width: 100%; }}
                .info-panel {{
                    padding: 20px;
                    background: #f8f9fa;
                    border-top: 2px solid #dee2e6;
                }}
                .info-panel h2 {{ margin-top: 0; color: #333; }}
                .summary-grid {{
                    display: grid;
                    grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
                    gap: 15px;
                    margin-bottom: 20px;
                }}
                .summary-card {{
                    background: white;
                    padding: 15px;
                    border-radius: 8px;
                    box-shadow: 0 1px 3px rgba(0,0,0,0.1);
                    text-align: center;
                }}
                .summary-card .value {{
                    font-size: 24px;
                    font-weight: bold;
                    color: #2c3e50;
                }}
                .summary-card .label {{
                    font-size: 12px;
                    color: #7f8c8d;
                    text-transform: uppercase;
                }}
                table {{
                    width: 100%;
                    border-collapse: collapse;
                    background: white;
                    border-radius: 8px;
                    overflow: hidden;
                }}
                th, td {{ padding: 10px 15px; text-align: left; border-bottom: 1px solid #eee; }}
                th {{ background: #2c3e50; color: white; }}
                tr:hover {{ background: #f5f5f5; }}
            </style>
        </head>
        <body>
            <div id="map"></div>
            <div class="info-panel">
                <h2>🚛 {route['start']} → {route['end']}</h2>
                <div class="summary-grid">
                    <div class="summary-card">
                        <div class="value">{route['distance_miles']} mi</div>
                        <div class="label">Total Distance</div>
                    </div>
                    <div class="summary-card">
                        <div class="value">{route['duration_hours']} hrs</div>
                        <div class="label">Drive Time</div>
                    </div>
                    <div class="summary-card">
                        <div class="value">${summary['total_fuel_cost_usd']}</div>
                        <div class="label">Total Fuel Cost</div>
                    </div>
                    <div class="summary-card">
                        <div class="value">{summary['total_gallons_used']} gal</div>
                        <div class="label">Total Gallons</div>
                    </div>
                    <div class="summary-card">
                        <div class="value">{summary['number_of_stops']}</div>
                        <div class="label">Fuel Stops</div>
                    </div>
                </div>
        """

        if fuel_stops:
            html += """
                <table>
                    <tr>
                        <th>#</th>
                        <th>Station</th>
                        <th>Location</th>
                        <th>Price/Gal</th>
                        <th>Gallons</th>
                        <th>Cost</th>
                        <th>Miles from Start</th>
                    </tr>
            """
            for stop in fuel_stops:
                html += f"""
                    <tr>
                        <td>{stop['sequence']}</td>
                        <td>{stop['station_name']}</td>
                        <td>{stop['city']}, {stop['state']}</td>
                        <td>${stop['price_per_gallon']}</td>
                        <td>{stop['gallons_filled']}</td>
                        <td>${stop['cost']}</td>
                        <td>{stop['distance_from_start_miles']}</td>
                    </tr>
                """
            html += "</table>"

        html += f"""
            </div>
            <script>
                var map = L.map('map').setView(
                    [{(start_lat+end_lat)/2}, {(start_lon+end_lon)/2}], 5
                );

                L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{
                    attribution: '© OpenStreetMap contributors'
                }}).addTo(map);

                var gasIcon = L.icon({{
                    iconUrl: 'https://raw.githubusercontent.com/pointhi/leaflet-color-markers/master/img/marker-icon-red.png',
                    shadowUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/images/marker-shadow.png',
                    iconSize: [25, 41],
                    iconAnchor: [12, 41],
                    popupAnchor: [1, -34],
                }});

                var routeCoords = {route_points};
                L.polyline(routeCoords, {{
                    color: '#3388ff', weight: 4, opacity: 0.8
                }}).addTo(map);

                L.marker([{start_lat}, {start_lon}])
                    .addTo(map)
                    .bindPopup('<b>START</b><br>{route["start"]}')
                    .openPopup();

                L.marker([{end_lat}, {end_lon}])
                    .addTo(map)
                    .bindPopup('<b>END</b><br>{route["end"]}');

                {markers_js}

                map.fitBounds(routeCoords);
            </script>
        </body>
        </html>
        """
        return html
