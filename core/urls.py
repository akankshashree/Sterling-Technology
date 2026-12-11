from django.urls import path
from core import views

app_name = 'core'

urlpatterns = [
    path('', views.dashboard_view, name='dashboard'),
    path('health/', views.health_view, name='health'),
    path('activity/', views.employee_activity_view, name='employee_activity'),
    path('import/', views.csv_import_view, name='csv_import'),
]
