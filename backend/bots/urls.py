from django.urls import include, path
from rest_framework.routers import DefaultRouter

from bots.views import (
    BotViewSet,
    backtest_grid,
    backtest_start,
    backtest_status,
    backtest_walk_forward,
    markets_list,
    presets_list,
    risk_guard,
    risk_guard_release,
    strategies_list,
)

router = DefaultRouter()
router.register(r"bots", BotViewSet, basename="bot")

urlpatterns = [
    path("strategies/", strategies_list, name="strategies-list"),
    path("markets/", markets_list, name="markets-list"),
    path("presets/", presets_list, name="presets-list"),
    path("risk-guard/", risk_guard, name="risk-guard"),
    path("risk-guard/release/", risk_guard_release, name="risk-guard-release"),
    path("backtest/", backtest_start, name="backtest-start"),
    path("backtest/grid/", backtest_grid, name="backtest-grid"),
    # Must precede the <task_id> route, which would otherwise swallow it
    path("backtest/walk-forward/", backtest_walk_forward, name="backtest-walk-forward"),
    path("backtest/<str:task_id>/", backtest_status, name="backtest-status"),
    path("", include(router.urls)),
]
