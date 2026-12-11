from django.core.management.base import BaseCommand, CommandError

from accounts import twofactor
from accounts.models import User


class Command(BaseCommand):
    help = 'Turn off two-factor authentication for a user who lost their phone and recovery codes.'

    def add_arguments(self, parser):
        parser.add_argument('email')

    def handle(self, *args, **opts):
        try:
            user = User.objects.get(email__iexact=opts['email'])
        except User.DoesNotExist:
            raise CommandError('No user with that email.')
        twofactor.disable_two_factor(user)
        self.stdout.write(self.style.SUCCESS(f'Two-factor authentication cleared for {user.email}.'))
