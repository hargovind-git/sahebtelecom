from django.conf import settings
from django.contrib import admin
from django.urls import include, path

from apps.core import views as core_views

admin.site.site_header = "Saheb Telecom ERP"
admin.site.site_title = "Saheb Telecom ERP"
admin.site.index_title = "Data administration"

urlpatterns = [
    path("", core_views.home, name="home"),
    path("services/", core_views.services_page, name="services"),
    path("contact/", core_views.contact_page, name="contact"),
    path("erp/admin/", admin.site.urls),
    path("erp/money/", include("apps.capital.urls")),
    path("erp/sales/", include("apps.sales.urls")),
    path("erp/stock/", include("apps.inventory.urls")),
    path("erp/buying/", include("apps.purchases.urls")),
    path("erp/repairs/", include("apps.repairs.urls")),
    path("erp/expenses/", include("apps.expenses.urls")),
    path("shop/", include("apps.orders.urls")),
    path("erp/", include("apps.core.urls")),
]

if settings.DEBUG:
    from django.conf.urls.static import static

    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
