from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from accounts.models import AuditLog, LoginHistory, Notification, User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ('email', 'full_name', 'phone', 'role', 'is_trainer', 'is_active', 'email_verified', 'totp_enabled')
    list_filter = ('role', 'is_trainer', 'is_active')
    search_fields = ('email', 'full_name', 'phone')
    ordering = ('full_name',)
    fieldsets = (
        (None, {'fields': ('email', 'phone', 'password')}),
        ('Profile & Role', {'fields': ('full_name', 'role', 'is_trainer', 'must_change_password', 'email_verified')}),
        ('Permissions', {'fields': ('is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions')}),
        ('Dates', {'fields': ('last_login', 'date_joined')}),
    )
    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': ('email', 'phone', 'full_name', 'role', 'is_trainer', 'password1', 'password2'),
        }),
    )


@admin.register(LoginHistory)
class LoginHistoryAdmin(admin.ModelAdmin):
    list_display = ('identifier', 'user', 'success', 'ip_address', 'timestamp')
    list_filter = ('success',)
    readonly_fields = ('user', 'identifier', 'ip_address', 'user_agent', 'success', 'timestamp')


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'actor', 'action', 'target_model', 'target_id')
    list_filter = ('action', 'target_model')
    readonly_fields = ('actor', 'action', 'target_model', 'target_id', 'summary', 'changes', 'ip_address', 'created_at')


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ('recipient', 'title', 'category', 'is_read', 'created_at')
    list_filter = ('category', 'is_read')
