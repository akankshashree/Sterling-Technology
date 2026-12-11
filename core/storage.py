"""
File storage that keeps uploads in the database.

Render's free plan wipes the server's disk on every restart and deploy, so
files saved to disk would vanish. This storage writes them to a table in
the database instead (the same Neon database that holds everything else).

Files that already exist on disk under MEDIA_ROOT (for example on a developer
PC) can still be read, so nothing already uploaded locally is lost.
"""
import os

from django.conf import settings
from django.core.files import File
from django.core.files.base import ContentFile
from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible


@deconstructible
class DatabaseStorage(Storage):
    def _model(self):
        from core.models import StoredFile  # imported late: storage is created at settings load
        return StoredFile

    def _legacy_path(self, name):
        root = getattr(settings, 'MEDIA_ROOT', None)
        if not root:
            return None
        full = os.path.abspath(os.path.join(str(root), name))
        if not full.startswith(os.path.abspath(str(root)) + os.sep):
            return None            # never read outside the media folder
        return full if os.path.isfile(full) else None

    # --- required by Django -------------------------------------------------
    def _open(self, name, mode='rb'):
        data = self._model().objects.filter(name=name).values_list('content', flat=True).first()
        if data is not None:
            return ContentFile(bytes(data), name=name)
        legacy = self._legacy_path(name)
        if legacy:
            return File(open(legacy, 'rb'), name=name)
        raise FileNotFoundError(name)

    def _save(self, name, content):
        content.seek(0)
        data = content.read()
        self._model().objects.create(name=name, content=data, size=len(data))
        return name

    def exists(self, name):
        return self._model().objects.filter(name=name).exists() or self._legacy_path(name) is not None

    def delete(self, name):
        self._model().objects.filter(name=name).delete()

    def size(self, name):
        size = self._model().objects.filter(name=name).values_list('size', flat=True).first()
        if size is not None:
            return size
        legacy = self._legacy_path(name)
        if legacy:
            return os.path.getsize(legacy)
        raise FileNotFoundError(name)

    def url(self, name):
        # Files are served only through the login-protected download views.
        return '#'
