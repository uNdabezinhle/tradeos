from django.urls import include, path
from rest_framework.routers import DefaultRouter

from marketplace.views import ListingViewSet, earnings, my_copies, settle, waive

router = DefaultRouter()
router.register(r"listings", ListingViewSet, basename="listing")

urlpatterns = [
    path("earnings/", earnings, name="marketplace-earnings"),
    path("my-copies/", my_copies, name="marketplace-my-copies"),
    path("settle/", settle, name="marketplace-settle"),
    path("charges/<uuid:charge_id>/waive/", waive, name="marketplace-waive"),
    path("", include(router.urls)),
]
