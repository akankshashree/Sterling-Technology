from django.urls import path
from leave import views

app_name = 'leave'

urlpatterns = [
    path('me/', views.my_leaves_view, name='my_leaves'),
    path('<int:pk>/cancel/', views.cancel_leave_view, name='cancel_leave'),
    path('<int:pk>/attachment/', views.leave_attachment_download_view, name='attachment_download'),
    path('approvals/', views.leave_approval_queue_view, name='approval_queue'),
    path('approvals/<int:pk>/decision/', views.leave_decision_view, name='decision'),
    path('calendar/', views.leave_calendar_view, name='calendar'),
    path('report/', views.leave_report_view, name='report'),
    path('policy/', views.leave_policy_view, name='policy'),
]
