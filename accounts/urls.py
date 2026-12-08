from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy
from accounts import views

app_name = 'accounts'

urlpatterns = [
    path('setup/', views.initial_setup_view, name='initial_setup'),
    path('register/', views.register_view, name='register'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('password/change/', views.change_password_view, name='change_password'),
    path(
        'password/reset/',
        auth_views.PasswordResetView.as_view(
            template_name='accounts/password_reset_form.html',
            email_template_name='accounts/password_reset_email.txt',
            subject_template_name='accounts/password_reset_subject.txt',
            success_url=reverse_lazy('accounts:password_reset_done'),
        ),
        name='password_reset',
    ),
    path(
        'password/reset/done/',
        auth_views.PasswordResetDoneView.as_view(
            template_name='accounts/password_reset_done.html',
        ),
        name='password_reset_done',
    ),
    path(
        'password/reset/<uidb64>/<token>/',
        auth_views.PasswordResetConfirmView.as_view(
            template_name='accounts/password_reset_confirm.html',
            success_url=reverse_lazy('accounts:password_reset_complete'),
        ),
        name='password_reset_confirm',
    ),
    path(
        'password/reset/complete/',
        auth_views.PasswordResetCompleteView.as_view(
            template_name='accounts/password_reset_complete.html',
        ),
        name='password_reset_complete',
    ),
    path('users/', views.account_list_view, name='account_list'),
    path('users/create/', views.account_create_view, name='account_create'),
    path('users/<int:pk>/toggle-active/', views.account_toggle_active_view, name='account_toggle_active'),
    path('users/<int:pk>/reset-password/', views.account_reset_password_view, name='account_reset_password'),
    path('login-history/', views.login_history_view, name='login_history'),
    path('audit-log/', views.audit_log_view, name='audit_log'),
    path('notifications/', views.notifications_view, name='notifications'),
    path('notifications/<int:pk>/read/', views.notification_mark_read_view, name='notification_mark_read'),
    path('notifications/read-all/', views.notifications_mark_all_read_view, name='notifications_mark_all_read'),
]
