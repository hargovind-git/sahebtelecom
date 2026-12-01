from django.urls import path

from . import views

app_name = "inventory"

urlpatterns = [
    path("", views.stock_list, name="list"),
    path("new/", views.product_new, name="product_new"),
    path("item/<int:pk>/", views.item_detail, name="item"),
    path("correct/", views.adjust, name="adjust"),
    path("starting/", views.starting_stock, name="starting"),
    path("starting/match/", views.match_books, name="match_books"),
]
