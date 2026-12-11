from django.apps import apps
from django.core.management.base import BaseCommand, CommandError

from core.integrity import find_violations


class Command(BaseCommand):
    help = 'Read-only scan: reports existing rows that would break the new database rules.'

    def handle(self, *args, **options):
        problems = find_violations(apps)
        if not problems:
            self.stdout.write(self.style.SUCCESS('All good: no existing data breaks the new rules.'))
            return
        for p in problems:
            self.stdout.write(self.style.ERROR(' - ' + p))
        raise CommandError(f'{len(problems)} problem(s) found. Fix them before applying the update.')
