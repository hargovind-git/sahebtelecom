from django.urls import path

from . import views

app_name = "repairs"

urlpatterns = [
    path("", views.repair_list, name="list"),
    path("new/", views.job_new, name="new"),
    path("job/<int:pk>/", views.job_detail, name="job"),
    path("job/<int:pk>/print/", views.job_print, name="print"),
    path("job/<int:pk>/cancel/", views.job_cancel, name="cancel"),
    path("job/<int:pk>/line/<int:line_pk>/remove/", views.remove_line, name="remove_line"),
]
