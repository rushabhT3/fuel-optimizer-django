from django.contrib import admin
from .models import FuelStation


@admin.register(FuelStation)
class FuelStationAdmin(admin.ModelAdmin):
    # Columns to display in the list view
    list_display = ("name", "city", "state", "retail_price", "latitude", "longitude")

    # Filters on the right sidebar
    list_filter = ("state",)

    # Search bar at the top
    search_fields = ("name", "city", "opis_id")

    # Sort by price by default (cheapest first)
    ordering = ("retail_price",)


