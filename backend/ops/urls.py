from django.urls import path

from ops.views import (
    DemoStatusView,
    HealthView,
    KillSwitchView,
    MetricsView,
    ResumeBeatView,
)

urlpatterns = [
    path("health/", HealthView.as_view(), name="ops-health"),
    path("demo-status/", DemoStatusView.as_view(), name="ops-demo-status"),
    path("kill-switch/", KillSwitchView.as_view(), name="ops-kill-switch"),
    path("beat/resume/", ResumeBeatView.as_view(), name="ops-beat-resume"),
    path("metrics/", MetricsView.as_view(), name="ops-metrics"),
]
