from django.urls import path

from pools import views

urlpatterns = [
    path("", views.pools, name="pools"),
    path("join/<str:code>/", views.join_preview, name="pool-join-preview"),
    path("<uuid:pk>/", views.pool_detail, name="pool-detail"),
    path("<uuid:pk>/contribute/", views.contribute, name="pool-contribute"),
    path("<uuid:pk>/withdraw/", views.withdraw, name="pool-withdraw"),
    path("<uuid:pk>/cancel/", views.cancel, name="pool-cancel"),
    path("<uuid:pk>/deal/", views.deal_now, name="pool-deal"),
    path("<uuid:pk>/pause/", views.pause, name="pool-pause"),
    path("<uuid:pk>/transactions/", views.transactions, name="pool-transactions"),
    path("<uuid:pk>/proposals/", views.proposals, name="pool-proposals"),
    path("<uuid:pk>/proposals/<uuid:proposal_id>/vote/", views.vote, name="pool-vote"),
]
