from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy
from accounts import status, views

app_name = 'accounts'

urlpatterns = [
    path('setup/', views.initial_setup_view, name='initial_setup'),
    path('register/', views.register_view, name='register'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('password/change/', views.change_password_view, name='change_password'),
    path('password/reset/', views.ThrottledPasswordResetView.as_view(), name='password_reset'),
    path(
        'password/reset/done/',
        auth_views.PasswordResetDoneView.as_view(
            template_name='accounts/password_reset_done.html',
        ),
        name='password_reset_done',
    ),
    path(
        'password/reset/<uidb64>/<token>/',
        views.VerifyingPasswordResetConfirmView.as_view(),
        name='password_reset_confirm',
    ),
    path(
        'password/reset/complete/',
        auth_views.PasswordResetCompleteView.as_view(
            template_name='accounts/password_reset_complete.html',
        ),
        name='password_reset_complete',
    ),
    path('verify-email/', views.verify_email_view, name='verify_email'),
    path('verify-email/resend/', views.verify_email_resend_view, name='verify_email_resend'),
    path('two-factor/', views.two_factor_setup_view, name='two_factor_setup'),
    path('two-factor/verify/', views.two_factor_verify_view, name='two_factor_verify'),
    path('users/<int:pk>/reset-2fa/', views.account_reset_2fa_view, name='account_reset_2fa'),
    path('users/', views.account_list_view, name='account_list'),
    path('users/create/', views.account_create_view, name='account_create'),
    path('users/<int:pk>/toggle-active/', views.account_toggle_active_view, name='account_toggle_active'),
    path('users/<int:pk>/reset-password/', views.account_reset_password_view, name='account_reset_password'),
    path('system-status/', status.system_status_view, name='system_status'),
    path('login-history/', views.login_history_view, name='login_history'),
    path('audit-log/', views.audit_log_view, name='audit_log'),
    path('notifications/', views.notifications_view, name='notifications'),
    path('notifications/<int:pk>/read/', views.notification_mark_read_view, name='notification_mark_read'),
    path('notifications/read-all/', views.notifications_mark_all_read_view, name='notifications_mark_all_read'),
]
