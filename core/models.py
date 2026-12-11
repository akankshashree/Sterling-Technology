from django.db import models
from django.utils import timezone


class StoredFile(models.Model):
    """
    One uploaded file (employee document, bill, leave attachment), kept in the
    database so it survives Render restarts and deploys, and is included in
    database backups. Files are only ever served through the protected
    download views, never by a public address.
    """

    name = models.CharField(max_length=255, unique=True)
    content = models.BinaryField()
    size = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.name
