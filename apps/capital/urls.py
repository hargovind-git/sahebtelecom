from django.urls import path

from . import views

app_name = "capital"

urlpatterns = [
    path("", views.overview, name="overview"),
    path("put-in/", views.money_in, name="money_in"),
    path("take-out/", views.money_out, name="money_out"),
    path("loans/new/", views.loan_new, name="loan_new"),
    path("loans/<int:pk>/", views.loan_detail, name="loan_detail"),
    path("investments/new/", views.investment_new, name="investment_new"),
    path("starting-balances/", views.opening_balances, name="opening"),
    path("cancel/<str:kind>/<int:pk>/", views.cancel, name="cancel"),
]
