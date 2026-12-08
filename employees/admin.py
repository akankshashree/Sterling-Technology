from django.contrib import admin
from employees.models import EmployeeDocument, EmployeeProfile, ProfileChangeRequest


@admin.register(EmployeeProfile)
class EmployeeProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'employee_code', 'designation', 'employment_type', 'date_of_joining')
    search_fields = ('user__full_name', 'user__email', 'employee_code', 'designation')


@admin.register(EmployeeDocument)
class EmployeeDocumentAdmin(admin.ModelAdmin):
    list_display = ('employee', 'doc_type', 'title', 'uploaded_at')
    list_filter = ('doc_type',)


@admin.register(ProfileChangeRequest)
class ProfileChangeRequestAdmin(admin.ModelAdmin):
    list_display = ('employee', 'field_name', 'status', 'created_at')
    list_filter = ('status', 'field_name')
