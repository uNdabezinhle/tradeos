from django.urls import path

from markets import views

urlpatterns = [
    path("", views.premium, name="premium"),
    path("alerts/", views.alerts, name="premium-alerts"),
    path("alerts/<int:pk>/", views.alert_delete, name="premium-alert-delete"),
    path("gap/simulate/", views.gap_simulate, name="gap-simulate"),
    path("gap/bots/", views.gap_bots, name="gap-bots"),
    path("gap/bots/<int:pk>/", views.gap_bot, name="gap-bot"),
]
