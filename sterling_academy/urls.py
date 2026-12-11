from django.conf import settings
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path(settings.ADMIN_URL, admin.site.urls),
    path('', include('core.urls')),
    path('accounts/', include('accounts.urls')),
    path('employees/', include('employees.urls')),
    path('leave/', include('leave.urls')),
    path('attendance/', include('attendance.urls')),
    path('training/', include('training.urls')),
    path('claims/', include('claims.urls')),
    path('finance/', include('finance.urls')),
]
