from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.files.storage import FileSystemStorage, Storage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateAIStorage(Storage):
    """Compatibility storage retained for already-applied migration history."""

    def __init__(self, location=None):
        backend = str(getattr(settings, "AI_PRIVATE_STORAGE_BACKEND", "filesystem") or "filesystem").lower()
        if backend == "filesystem":
            fallback_location = settings.BASE_DIR.parent / f"{settings.BASE_DIR.name}_private_ai_media"
            self._backend = FileSystemStorage(
                location=location or getattr(settings, "AI_PRIVATE_MEDIA_ROOT", fallback_location),
                base_url=None,
            )
            return
        if backend != "s3":
            raise ImproperlyConfigured("AI_PRIVATE_STORAGE_BACKEND must be filesystem or s3.")
        try:
            from storages.backends.s3boto3 import S3Boto3Storage
        except ImportError as exc:
            raise ImproperlyConfigured("django-storages and boto3 are required for private S3 storage.") from exc

        bucket_name = str(getattr(settings, "AI_PRIVATE_S3_BUCKET", "") or "").strip()
        access_key = str(getattr(settings, "AI_PRIVATE_S3_ACCESS_KEY", "") or "").strip()
        secret_key = str(getattr(settings, "AI_PRIVATE_S3_SECRET_KEY", "") or "").strip()
        if not bucket_name or not access_key or not secret_key:
            raise ImproperlyConfigured("Private S3 bucket and credentials must be configured.")
        self._backend = S3Boto3Storage(
            bucket_name=bucket_name,
            access_key=access_key,
            secret_key=secret_key,
            endpoint_url=(getattr(settings, "AI_PRIVATE_S3_ENDPOINT", "") or None),
            region_name=getattr(settings, "AI_PRIVATE_S3_REGION", "us-east-1"),
            default_acl="private",
            querystring_auth=True,
            file_overwrite=False,
            custom_domain=None,
            location="",
        )
        self._remote = True

    def _open(self, name, mode="rb"):
        return self._backend.open(name, mode)

    def _save(self, name, content):
        return self._backend.save(name, content)

    def _delete(self, name):
        return self._backend.delete(name)

    def delete(self, name):
        return self._backend.delete(name)

    def exists(self, name):
        return self._backend.exists(name)

    def size(self, name):
        return self._backend.size(name)

    def listdir(self, path):
        return self._backend.listdir(path)

    def path(self, name):
        if getattr(self, "_remote", False):
            raise NotImplementedError("Private S3 AI files do not have a local filesystem path.")
        return self._backend.path(name)

    def url(self, name):
        raise ValueError("Private AI files do not have public URLs.")

    def get_accessed_time(self, name):
        return self._backend.get_accessed_time(name)

    def get_created_time(self, name):
        return self._backend.get_created_time(name)

    def get_modified_time(self, name):
        return self._backend.get_modified_time(name)


private_ai_storage = PrivateAIStorage()
