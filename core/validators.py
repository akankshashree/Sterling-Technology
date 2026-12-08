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
