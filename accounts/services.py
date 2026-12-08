"""
Audit logging and notification services (NFR-01, NTF-01, NTF-02).
"""
import logging
from django.conf import settings
from django.core.mail import send_mail
from accounts.models import AuditLog, Notification, User

logger = logging.getLogger(__name__)


def get_client_ip(request):
    if not request:
        return None
    xff = request.META.get('HTTP_X_FORWARDED_FOR')
    if xff:
        return xff.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR')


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
                fail_silently=True,
            )
        except Exception as exc:
            logger.warning('Failed to send email notification to %s: %s', recipient.email, exc)
    return notif


def notify_directors(title, message, link='', category=Notification.Category.GENERAL, send_email=True):
    """Notify all active Director accounts."""
    directors = User.objects.filter(role=User.Role.DIRECTOR, is_active=True)
    for director in directors:
        notify_user(director, title, message, link=link, category=category, send_email=send_email)
