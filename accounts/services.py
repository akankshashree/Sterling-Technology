"""
Audit logging and notification services (NFR-01, NTF-01, NTF-02).
"""
import logging
from django.conf import settings
from django.core.mail import send_mail
from accounts.models import AuditLog, Notification, User

logger = logging.getLogger(__name__)


def get_client_ip(request):
    """
    Return the real client IP.

    X-Forwarded-For is a comma-separated list where anyone can PREPEND fake
    values, but each trusted proxy APPENDS the address it actually saw. So we
    count from the right: with TRUSTED_PROXY_COUNT=1 the last entry is the one
    our own proxy recorded. The left-most value is never trusted.
    """
    if not request:
        return None
    count = getattr(settings, 'TRUSTED_PROXY_COUNT', 1)
    xff = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if count > 0 and xff:
        parts = [p.strip() for p in xff.split(',') if p.strip()]
        if len(parts) >= count:
            return parts[-count]
    return request.META.get('REMOTE_ADDR')


def get_login_identifier(request, credentials=None):
    """
    The email/phone a visitor typed on the login form, normalised.
    Used by django-axes so failed attempts are counted per account
    (our login form calls the field "identifier", not "username"/"email").
    """
    credentials = credentials or {}
    value = credentials.get('username') or (request.POST.get('identifier') if request else '') or ''
    return value.strip().lower() or None


def log_audit(actor, action, target_model, target_id='', summary='', changes=None, request=None):
    """Record an immutable audit log entry."""
    return AuditLog.objects.create(
        actor=actor if (actor and getattr(actor, 'is_authenticated', False)) else None,
        action=action,
        target_model=target_model,
        target_id=str(target_id or ''),
        summary=summary,
        changes=changes or {},
        ip_address=get_client_ip(request),
    )


def notify_user(recipient, title, message, link='', category=Notification.Category.GENERAL, send_email=True):
    """Create an in-app notification and optionally dispatch an email."""
    if not recipient or not recipient.is_active:
        return None
    notif = Notification.objects.create(
        recipient=recipient,
        title=title[:160],
        message=message,
        link=link[:255] if link else '',
        category=category,
    )
    if send_email and recipient.email:
        try:
            send_mail(
                subject=f'[Sterling AI Academy] {title}',
                message=message,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[recipient.email],
                fail_silently=False,
            )
        except Exception as exc:
            logger.warning('Failed to send email notification to %s: %s', recipient.email, exc)
    return notif


def notify_directors(title, message, link='', category=Notification.Category.GENERAL, send_email=True):
    """Notify all active Director accounts."""
    directors = User.objects.filter(role=User.Role.DIRECTOR, is_active=True)
    for director in directors:
        notify_user(director, title, message, link=link, category=category, send_email=send_email)


def notify_management(title, message, link='', category=Notification.Category.GENERAL, send_email=True):
    """Notify every active Director and Admin (for approvals that both can action)."""
    for person in User.objects.filter(role__in=[User.Role.DIRECTOR, User.Role.ADMIN], is_active=True):
        notify_user(person, title, message, link=link, category=category, send_email=send_email)
