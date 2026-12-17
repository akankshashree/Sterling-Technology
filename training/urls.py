from django.urls import path
from training import views

app_name = 'training'

urlpatterns = [
    path('schools/', views.school_list_view, name='school_list'),
    path('schools/<int:pk>/edit/', views.school_edit_view, name='school_edit'),
    path('schools/map-data/', views.school_map_data_view, name='school_map_data'),
    path('schools/quick-add/', views.school_quick_add_view, name='school_quick_add'),
    path('schools/search/', views.school_search_view, name='school_search'),
    path('courses/', views.course_list_view, name='course_list'),
    path('courses/<int:pk>/edit/', views.course_edit_view, name='course_edit'),
    path('my-sessions/', views.my_sessions_view, name='my_sessions'),
    path('timetable/', views.session_timetable_view, name='timetable'),
    path('sessions/create/', views.session_create_view, name='session_create'),
    path('sessions/<int:pk>/', views.session_detail_view, name='session_detail'),
    path('sessions/<int:pk>/edit/', views.session_edit_view, name='session_edit'),
    path('reports/', views.training_report_view, name='report'),
]
