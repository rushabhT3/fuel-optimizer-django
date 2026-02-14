from django.urls import path
from .views import OptimalRouteView, RouteMapView

urlpatterns = [
    path("route/optimize/", OptimalRouteView.as_view(), name="optimize-route"),
    path("route/map/", RouteMapView.as_view(), name="route-map"),
]
