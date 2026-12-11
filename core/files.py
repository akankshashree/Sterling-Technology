import mimetypes
import os

from django.http import FileResponse, Http404


def file_response(field_file, missing_message='File not found.'):
    """Send a stored upload as a download. The caller must already have checked permission."""
    if not field_file or not field_file.name:
        raise Http404(missing_message)
    storage = field_file.storage
    if not storage.exists(field_file.name):
        raise Http404(missing_message)
    handle = storage.open(field_file.name, 'rb')
    content_type = mimetypes.guess_type(field_file.name)[0] or 'application/octet-stream'
    return FileResponse(
        handle,
        as_attachment=True,
        filename=os.path.basename(field_file.name),
        content_type=content_type,
    )
