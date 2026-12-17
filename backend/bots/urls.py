from django.urls import include, path
from rest_framework.routers import DefaultRouter

from bots.views import (
    BotViewSet,
    CustomStrategyViewSet,
    backtest_grid,
    backtest_optimize,
    backtest_start,
    backtest_status,
    backtest_walk_forward,
    markets_list,
    markets_sync,
    presets_list,
    risk_guard,
    risk_guard_release,
    rules_catalogue,
    rules_validate,
    strategies_list,
    tradingview_hook,
)

router = DefaultRouter()
router.register(r"bots", BotViewSet, basename="bot")
router.register(r"custom-strategies", CustomStrategyViewSet, basename="custom-strategy")

urlpatterns = [
    path("strategies/", strategies_list, name="strategies-list"),
    path("markets/", markets_list, name="markets-list"),
    path("markets/sync/", markets_sync, name="markets-sync"),
    path("presets/", presets_list, name="presets-list"),
    path("risk-guard/", risk_guard, name="risk-guard"),
    path("hooks/tradingview/<str:token>/", tradingview_hook, name="tradingview-hook"),
    path("rules/", rules_catalogue, name="rules-catalogue"),
    path("rules/validate/", rules_validate, name="rules-validate"),
    path("risk-guard/release/", risk_guard_release, name="risk-guard-release"),
    path("backtest/", backtest_start, name="backtest-start"),
    path("backtest/grid/", backtest_grid, name="backtest-grid"),
    path("backtest/optimize/", backtest_optimize, name="backtest-optimize"),
    # Must precede the <task_id> route, which would otherwise swallow it
    path("backtest/walk-forward/", backtest_walk_forward, name="backtest-walk-forward"),
    path("backtest/<str:task_id>/", backtest_status, name="backtest-status"),
    path("", include(router.urls)),
]
