from django.urls import path

from accounts.views import (
    AccountDeleteView,
    AuthConfigView,
    CredentialHealthView,
    CredentialListCreateView,
    DataExportView,
    EnableLiveTradingView,
    LegacyTokenRefreshView,
    LoginView,
    MeView,
    RegisterView,
    TotpConfirmView,
    TotpEnrolView,
)

urlpatterns = [
    path("register/", RegisterView.as_view(), name="auth-register"),
    path("login/", LoginView.as_view(), name="auth-login"),
    path("refresh/", LegacyTokenRefreshView.as_view(), name="auth-refresh"),
    path("config/", AuthConfigView.as_view(), name="auth-config"),
    path("me/", MeView.as_view(), name="auth-me"),
    path("me/delete/", AccountDeleteView.as_view(), name="auth-delete"),
    path("me/export/", DataExportView.as_view(), name="auth-export"),
    path("totp/enrol/", TotpEnrolView.as_view(), name="auth-totp-enrol"),
    path("totp/confirm/", TotpConfirmView.as_view(), name="auth-totp-confirm"),
    path("credentials/", CredentialListCreateView.as_view(), name="auth-credentials"),
    path("credentials/health/", CredentialHealthView.as_view(), name="auth-credentials-health"),
    path("live/enable/", EnableLiveTradingView.as_view(), name="auth-live-enable"),
]
