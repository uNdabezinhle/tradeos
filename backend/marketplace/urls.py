from django.urls import include, path
from rest_framework.routers import DefaultRouter

from marketplace.views import (
    ListingViewSet,
    earnings,
    my_copies,
    payout_account,
    settle,
    waive,
)

router = DefaultRouter()
router.register(r"listings", ListingViewSet, basename="listing")

urlpatterns = [
    path("earnings/", earnings, name="marketplace-earnings"),
    path("payout-account/", payout_account, name="marketplace-payout-account"),
    path("my-copies/", my_copies, name="marketplace-my-copies"),
    path("settle/", settle, name="marketplace-settle"),
    path("charges/<uuid:charge_id>/waive/", waive, name="marketplace-waive"),
    path("", include(router.urls)),
]
