from django.urls import path
from core import pwa, views

app_name = 'core'

urlpatterns = [
    path('', views.dashboard_view, name='dashboard'),
    path('health/', views.health_view, name='health'),
    path('manifest.webmanifest', pwa.manifest_view, name='manifest'),
    path('sw.js', pwa.service_worker_view, name='service_worker'),
    path('offline/', pwa.offline_view, name='offline'),
    path('activity/', views.employee_activity_view, name='employee_activity'),
    path('import/', views.csv_import_view, name='csv_import'),
]
