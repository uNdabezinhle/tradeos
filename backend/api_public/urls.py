from django.urls import path

from api_public.views import PublicBotDetailView, PublicBotListView, PublicBotTradesView

urlpatterns = [
    path("bots/", PublicBotListView.as_view(), name="public-bots"),
    path("bots/<uuid:bot_id>/", PublicBotDetailView.as_view(), name="public-bot-detail"),
    path(
        "bots/<uuid:bot_id>/trades/",
        PublicBotTradesView.as_view(),
        name="public-bot-trades",
    ),
]
