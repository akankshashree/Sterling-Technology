from django.contrib import admin
from training.models import Course, School, SessionAssignment, SessionLog, TrainingSession


@admin.register(School)
class SchoolAdmin(admin.ModelAdmin):
    list_display = ('name', 'contact_person', 'phone', 'is_active')
    search_fields = ('name', 'contact_person')


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ('name', 'code', 'duration_hours', 'fee_amount', 'is_active')


@admin.register(TrainingSession)
class TrainingSessionAdmin(admin.ModelAdmin):
    list_display = ('course', 'school', 'location_type', 'date', 'start_time', 'end_time', 'status')
    list_filter = ('status', 'location_type', 'date')


@admin.register(SessionAssignment)
class SessionAssignmentAdmin(admin.ModelAdmin):
    list_display = ('session', 'trainer', 'is_substitute')


@admin.register(SessionLog)
class SessionLogAdmin(admin.ModelAdmin):
    list_display = ('session', 'outcome_status', 'student_count', 'recorded_by')
