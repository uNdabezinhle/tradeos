from django.urls import path

from accounts.account_views import (
    LogoutAllView,
    MfaView,
    PasswordView,
    ProfileView,
    RemoveOtpView,
    SessionDetailView,
    SessionsView,
)

urlpatterns = [
    path("profile/", ProfileView.as_view(), name="account-profile"),
    path("password/", PasswordView.as_view(), name="account-password"),
    path("mfa/", MfaView.as_view(), name="account-mfa"),
    path("mfa/otp/remove/", RemoveOtpView.as_view(), name="account-mfa-otp-remove"),
    path("sessions/", SessionsView.as_view(), name="account-sessions"),
    path("sessions/logout-all/", LogoutAllView.as_view(), name="account-logout-all"),
    path("sessions/<str:session_id>/", SessionDetailView.as_view(), name="account-session"),
]
