from django.urls import path

from wallet import funding_views as fv
from wallet.views import AccountListView, AllocateView, DeallocateView, SeedCashView

urlpatterns = [
    path("accounts/", AccountListView.as_view(), name="wallet-accounts"),
    path("allocate/", AllocateView.as_view(), name="wallet-allocate"),
    path("deallocate/", DeallocateView.as_view(), name="wallet-deallocate"),
    path("seed/", SeedCashView.as_view(), name="wallet-seed"),
    path("funding/", fv.overview, name="wallet-funding"),
    path("deposits/", fv.create_deposit, name="wallet-deposit"),
    path("deposits/<str:reference>/verify/", fv.verify_deposit, name="wallet-deposit-verify"),
    path("banks/", fv.banks, name="wallet-banks"),
    path("payout-methods/", fv.add_payout_method, name="wallet-payout-method"),
    path("payout-methods/<uuid:method_id>/", fv.remove_payout_method,
         name="wallet-payout-method-remove"),
    path("withdrawals/", fv.create_withdrawal, name="wallet-withdrawal"),
    path("withdrawals/<uuid:withdrawal_id>/cancel/", fv.cancel_withdrawal,
         name="wallet-withdrawal-cancel"),
]
