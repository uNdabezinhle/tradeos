from django.urls import path

from competitions import views

urlpatterns = [
    path("", views.competitions, name="competitions"),
    path("<uuid:pk>/", views.detail, name="competition-detail"),
    path("<uuid:pk>/join/", views.join_view, name="competition-join"),
    path("<uuid:pk>/leave/", views.leave_view, name="competition-leave"),
]
