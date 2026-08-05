from django.urls import path

from . import views

app_name = "monitor"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("hosts/", views.host_list, name="host_list"),
    path("hosts/novo/", views.host_create, name="host_create"),
    path("hosts/<int:pk>/editar/", views.host_edit, name="host_edit"),
    path("hosts/<int:pk>/remover/", views.host_delete, name="host_delete"),
    path("hosts/<int:pk>/", views.host_detail, name="host_detail"),
    path("hosts/<int:pk>/testar/", views.rodar_check, name="rodar_check"),
    path("hosts/<int:pk>/status/", views.host_status, name="host_status"),
    path("testar-todos/", views.rodar_todos, name="rodar_todos"),
    path("status-execucao/", views.status_execucao, name="status_execucao"),
    path("exportar/csv/", views.exportar_csv, name="exportar_csv"),
    path("exportar/pdf/", views.exportar_pdf, name="exportar_pdf"),
]
