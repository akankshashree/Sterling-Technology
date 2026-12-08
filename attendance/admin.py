from django.contrib import admin
from attendance.models import AttendanceCorrectionRequest, AttendanceRecord


@admin.register(AttendanceRecord)
class AttendanceRecordAdmin(admin.ModelAdmin):
    list_display = ('employee', 'date', 'check_in', 'check_out', 'status')
    list_filter = ('status', 'date')


@admin.register(AttendanceCorrectionRequest)
class AttendanceCorrectionRequestAdmin(admin.ModelAdmin):
    list_display = ('employee', 'date', 'requested_check_in', 'requested_check_out', 'status')
    list_filter = ('status',)
