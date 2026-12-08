from django.urls import path
from employees import views

app_name = 'employees'

urlpatterns = [
    path('me/', views.my_profile_view, name='my_profile'),
    path('', views.employee_list_view, name='employee_list'),
    path('<int:pk>/', views.employee_detail_view, name='employee_detail'),
    path('documents/<int:pk>/download/', views.document_download_view, name='document_download'),
    path('change-requests/', views.profile_change_queue_view, name='profile_change_queue'),
    path('change-requests/<int:pk>/decision/', views.profile_change_decision_view, name='profile_change_decision'),
]
