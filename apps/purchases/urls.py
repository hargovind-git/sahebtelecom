from django.urls import path

from . import views

app_name = "purchases"

urlpatterns = [
    path("", views.overview, name="overview"),
    path("supplier/new/", views.supplier_new, name="supplier_new"),
    path("supplier/<int:pk>/", views.supplier_detail, name="supplier"),
    path("bill/new/", views.bill_new, name="bill_new"),
    path("bill/<int:pk>/", views.bill_detail, name="bill"),
    path("bill/<int:pk>/cancel/", views.bill_cancel, name="bill_cancel"),
    path("old-phones/", views.buyback_list, name="buyback"),
    path("old-phones/<int:pk>/id/", views.buyback_id_proof, name="buyback_id"),
    path("old-phones/<int:pk>/cancel/", views.buyback_cancel, name="buyback_cancel"),
]
