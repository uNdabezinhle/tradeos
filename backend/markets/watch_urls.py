from django.urls import path

from markets import views

urlpatterns = [
    path("alerts/", views.watch_alerts, name="watch-alerts"),
    path("alerts/<int:pk>/", views.watch_alert, name="watch-alert"),
    path("check/", views.watch_check, name="watch-check"),
    path("events/", views.events, name="market-events"),
]
