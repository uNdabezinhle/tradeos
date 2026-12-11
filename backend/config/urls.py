"""Root URL configuration — API v1."""

from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/auth/", include("accounts.urls")),
    path("api/v1/account/", include("accounts.account_urls")),
    path("api/v1/wallet/", include("wallet.urls")),
    path("api/v1/notifications/", include("notifications.urls")),
    path("api/v1/tax/", include("tax.urls")),
    path("api/v1/competitions/", include("competitions.urls")),
    path("api/v1/premium/", include("markets.urls")),
    path("api/v1/watchlist/", include("markets.watch_urls")),
    path("api/v1/billing/", include("billing.urls")),
    path("api/v1/ops/", include("ops.urls")),
    path("api/v1/public/", include("api_public.urls")),
    path("api/v1/marketplace/", include("marketplace.urls")),
    path("api/v1/pools/", include("pools.urls")),
    path("api/v1/", include("bots.urls")),
]
