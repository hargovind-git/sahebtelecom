from django.urls import path

from . import views

app_name = "sales"

urlpatterns = [
    path("", views.sales_list, name="list"),
    path("new/", views.bill_new, name="new"),
    path("bill/<int:pk>/", views.invoice_detail, name="invoice"),
    path("bill/<int:pk>/print/", views.invoice_print, name="print"),
    path("bill/<int:pk>/cancel/", views.invoice_cancel, name="cancel"),
    path("customers/", views.customers, name="customers"),
    path("customers/new/", views.customer_new, name="customer_new"),
    path("customers/<int:pk>/", views.customer_detail, name="customer"),
]
