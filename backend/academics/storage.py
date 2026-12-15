"""
Private file storage for Academic Task attachments.

Files live under settings.PRIVATE_MEDIA_ROOT, which is OUTSIDE MEDIA_ROOT, so they are never reachable through
the public /media/ or /api/media/ routes (core.media_views.safe_media_serve serves MEDIA_ROOT without auth).
The only way to read a file is the scoped download endpoint
GET /api/academics/tasks/{id}/attachments/{att_id}/.
"""
import os
import uuid

from django.conf import settings
from django.core.files.storage import FileSystemStorage

from core.validators import validate_file_security

ATTACHMENT_ALLOWED_EXTENSIONS = [
    '.pdf', '.jpg', '.jpeg', '.png', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx',
]
ATTACHMENT_MAX_SIZE = 10 * 1024 * 1024  # 10 MB
MAX_FILES_PER_UPLOAD = 10


class PrivateMediaStorage(FileSystemStorage):
    """FileSystemStorage rooted at PRIVATE_MEDIA_ROOT (read at call time, so tests can override it). No URLs."""

    def __init__(self):
        super().__init__(base_url=None)

    @property
    def base_location(self):
        return str(settings.PRIVATE_MEDIA_ROOT)

    @property
    def location(self):
        return os.path.abspath(self.base_location)

    def url(self, name):
        raise NotImplementedError('Academic task attachments have no public URL; use the download endpoint.')


_private_storage = PrivateMediaStorage()


def private_storage():
    """Callable storage (referenced by the migration as a function, not a serialized instance)."""
    return _private_storage


def attachment_upload_to(instance, filename):
    """Non-guessable path: academic_tasks/<random>/<random><ext>. The original name is kept in original_name."""
    ext = os.path.splitext(filename or '')[1].lower()
    return f"academic_tasks/{uuid.uuid4().hex}/{uuid.uuid4().hex}{ext}"


def validate_attachment_file(file):
    """Same checks as core.validators.validate_batch_resource_file, with the Academic Tasks allowlist and 10 MB."""
    return validate_file_security(
        file,
        allowed_extensions=ATTACHMENT_ALLOWED_EXTENSIONS,
        max_size_bytes=ATTACHMENT_MAX_SIZE,
        file_type_name='task attachment',
    )
