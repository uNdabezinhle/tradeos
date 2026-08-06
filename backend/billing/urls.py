from django.urls import path

from billing.seat_views import (
    ApiKeyListCreateView,
    ApiKeyRevokeView,
    SeatAcceptView,
    SeatListInviteView,
    SeatRevokeView,
)
from billing.views import (
    CancelSubscriptionView,
    CheckoutView,
    InvoiceListView,
    PaystackVerifyView,
    PaystackWebhookView,
    StripeWebhookView,
    SubscriptionView,
    TierListView,
)

urlpatterns = [
    path("tiers/", TierListView.as_view(), name="billing-tiers"),
    path("subscription/", SubscriptionView.as_view(), name="billing-subscription"),
    path("subscription/checkout/", CheckoutView.as_view(), name="billing-checkout"),
    path("subscription/paystack/verify/", PaystackVerifyView.as_view(), name="billing-paystack-verify"),
    path("subscription/cancel/", CancelSubscriptionView.as_view(), name="billing-cancel"),
    path("invoices/", InvoiceListView.as_view(), name="billing-invoices"),
    path("seats/", SeatListInviteView.as_view(), name="billing-seats"),
    path("seats/<uuid:membership_id>/accept/", SeatAcceptView.as_view(), name="billing-seat-accept"),
    path("seats/<uuid:membership_id>/revoke/", SeatRevokeView.as_view(), name="billing-seat-revoke"),
    path("api-keys/", ApiKeyListCreateView.as_view(), name="billing-api-keys"),
    path("api-keys/<uuid:key_id>/revoke/", ApiKeyRevokeView.as_view(), name="billing-api-key-revoke"),
    path("webhooks/paystack/", PaystackWebhookView.as_view(), name="webhook-paystack"),
    path("webhooks/stripe/", StripeWebhookView.as_view(), name="webhook-stripe"),
]
