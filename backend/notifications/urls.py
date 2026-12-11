from django.urls import path

from notifications import views

urlpatterns = [
    path("", views.inbox, name="notifications"),
    path("read/", views.mark_read, name="notifications-read"),
    path("preferences/", views.preferences, name="notifications-preferences"),
    path("telegram/link/", views.telegram_link, name="notifications-telegram-link"),
    path("telegram/unlink/", views.telegram_unlink, name="notifications-telegram-unlink"),
    path("telegram/webhook/<str:secret>/", views.telegram_webhook,
         name="notifications-telegram-webhook"),
    path("test/", views.send_test, name="notifications-test"),
    path("push/devices/", views.push_device, name="notifications-push-device"),
]
