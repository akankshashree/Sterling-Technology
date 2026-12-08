"""
Global template context processors for navigation, branding, and notification badges.
"""
from accounts.models import Notification


def academy_context(request):
    ctx = {
        'ACADEMY_NAME': 'Sterling AI Academy',
        'ORG_NAME': 'Sterling AI Technologies',
        'unread_notifications_count': 0,
        'recent_notifications': [],
    }
    if request.user.is_authenticated:
        qs = Notification.objects.filter(recipient=request.user)
        ctx['unread_notifications_count'] = qs.filter(is_read=False).count()
        ctx['recent_notifications'] = list(qs[:6])
    return ctx
