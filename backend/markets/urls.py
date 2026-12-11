from django.urls import path

from markets import views

urlpatterns = [
    path("", views.premium, name="premium"),
    path("alerts/", views.alerts, name="premium-alerts"),
    path("alerts/<int:pk>/", views.alert_delete, name="premium-alert-delete"),
]
