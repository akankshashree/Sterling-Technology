from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from accounts.models import User


class Command(BaseCommand):
    help = "Mark a user's email as verified (use if the verification email cannot be delivered)."

    def add_arguments(self, parser):
        parser.add_argument('email')

    def handle(self, *args, **opts):
        try:
            user = User.objects.get(email__iexact=opts['email'])
        except User.DoesNotExist:
            raise CommandError('No user with that email.')
        user.email_verified = True
        user.email_verified_at = timezone.now()
        user.save(update_fields=['email_verified', 'email_verified_at'])
        self.stdout.write(self.style.SUCCESS(f'{user.email} is now marked as verified.'))
