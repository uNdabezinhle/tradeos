from django.urls import include, path
from rest_framework.routers import DefaultRouter

from bots.views import (
    BotViewSet,
    backtest_grid,
    backtest_start,
    backtest_status,
    strategies_list,
)

router = DefaultRouter()
router.register(r"bots", BotViewSet, basename="bot")

urlpatterns = [
    path("strategies/", strategies_list, name="strategies-list"),
    path("backtest/", backtest_start, name="backtest-start"),
    path("backtest/grid/", backtest_grid, name="backtest-grid"),
    path("backtest/<str:task_id>/", backtest_status, name="backtest-status"),
    path("", include(router.urls)),
]
