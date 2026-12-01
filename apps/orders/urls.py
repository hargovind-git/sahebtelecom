from django.urls import path

from . import views

app_name = "orders"

urlpatterns = [
    # Public shop
    path("", views.shop, name="shop"),
    path("product/<slug:slug>/", views.product_detail, name="product_detail"),
    path("cart/", views.cart_view, name="cart"),
    path("cart/add/<int:variant_id>/", views.cart_add, name="cart_add"),
    path("cart/update/", views.cart_update, name="cart_update"),
    path("cart/remove/<int:variant_id>/", views.cart_remove, name="cart_remove"),
    path("checkout/", views.checkout, name="checkout"),
    path("order/<path:number>/", views.confirmation, name="confirmation"),
    # ERP
    path("erp/orders/", views.erp_orders_list, name="erp_list"),
    path("erp/orders/<int:pk>/", views.erp_order_detail, name="erp_detail"),
]
