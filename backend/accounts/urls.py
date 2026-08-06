from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from accounts.views import (
    AccountDeleteView,
    CredentialHealthView,
    CredentialListCreateView,
    DataExportView,
    EnableLiveTradingView,
    LoginView,
    MeView,
    RegisterView,
    TotpConfirmView,
    TotpEnrolView,
)

urlpatterns = [
    path("register/", RegisterView.as_view(), name="auth-register"),
    path("login/", LoginView.as_view(), name="auth-login"),
    path("refresh/", TokenRefreshView.as_view(), name="auth-refresh"),
    path("me/", MeView.as_view(), name="auth-me"),
    path("me/delete/", AccountDeleteView.as_view(), name="auth-delete"),
    path("me/export/", DataExportView.as_view(), name="auth-export"),
    path("totp/enrol/", TotpEnrolView.as_view(), name="auth-totp-enrol"),
    path("totp/confirm/", TotpConfirmView.as_view(), name="auth-totp-confirm"),
    path("credentials/", CredentialListCreateView.as_view(), name="auth-credentials"),
    path("credentials/health/", CredentialHealthView.as_view(), name="auth-credentials-health"),
    path("live/enable/", EnableLiveTradingView.as_view(), name="auth-live-enable"),
]
