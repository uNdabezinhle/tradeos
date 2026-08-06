from django.urls import path

from wallet.views import AccountListView, AllocateView, DeallocateView, SeedCashView

urlpatterns = [
    path("accounts/", AccountListView.as_view(), name="wallet-accounts"),
    path("allocate/", AllocateView.as_view(), name="wallet-allocate"),
    path("deallocate/", DeallocateView.as_view(), name="wallet-deallocate"),
    path("seed/", SeedCashView.as_view(), name="wallet-seed"),
]
