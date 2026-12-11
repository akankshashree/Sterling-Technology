"""
Shared file upload and domain validators.
"""
import os
from django.conf import settings
from django.core.exceptions import ValidationError


def validate_upload_file(file_obj):
    """Ensure uploaded documents/bills are PDF or common images within size limit."""
    if not file_obj:
        return
    ext = os.path.splitext(file_obj.name)[1].lower()
    allowed = getattr(settings, 'ALLOWED_UPLOAD_EXTENSIONS', {'.pdf', '.png', '.jpg', '.jpeg'})
    if ext not in allowed:
        raise ValidationError(f'Unsupported file type "{ext}". Allowed types: PDF, PNG, JPG, JPEG.')
    max_bytes = getattr(settings, 'MAX_UPLOAD_SIZE_BYTES', 5 * 1024 * 1024)
    if file_obj.size > max_bytes:
        raise ValidationError(f'File size exceeds the {max_bytes // (1024 * 1024)} MB limit.')
    _check_content_matches_extension(file_obj, ext)


_SIGNATURES = {
    '.pdf': (b'%PDF-',),
    '.png': (b'\x89PNG\r\n\x1a\n',),
    '.jpg': (b'\xff\xd8\xff',),
    '.jpeg': (b'\xff\xd8\xff',),
}


def _check_content_matches_extension(file_obj, ext):
    """Reject a file whose first bytes do not match its extension (e.g. a script renamed to .pdf)."""
    signatures = _SIGNATURES.get(ext)
    if not signatures:
        return
    try:
        file_obj.seek(0)
        head = file_obj.read(16)
        file_obj.seek(0)
    except Exception:
        return
    if not any(head.startswith(sig) for sig in signatures):
        raise ValidationError('This file does not look like a real %s file.' % ext.lstrip('.').upper())
