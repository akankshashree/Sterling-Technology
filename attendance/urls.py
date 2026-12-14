from django.urls import path
from attendance import views

app_name = 'attendance'

urlpatterns = [
    path('me/', views.my_attendance_view, name='my_attendance'),
    path('check-in/', views.check_in_view, name='check_in'),
    path('check-out/', views.check_out_view, name='check_out'),
    path('staff/', views.staff_attendance_view, name='staff_attendance'),
    path('staff/mark-absent/', views.mark_absent_view, name='mark_absent'),
    path('staff/unmark-absent/', views.unmark_absent_view, name='unmark_absent'),
    path('corrections/', views.correction_queue_view, name='correction_queue'),
    path('corrections/<int:pk>/decision/', views.correction_decision_view, name='correction_decision'),
]
