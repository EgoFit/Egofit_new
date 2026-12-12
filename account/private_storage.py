from __future__ import annotations

from pathlib import Path

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.files.storage import FileSystemStorage, Storage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateCoachResumeStorage(Storage):
    """Storage for coach application PDFs with no public URL support."""

    def __init__(self, location=None):
        backend = str(
            getattr(settings, "COACH_RESUME_PRIVATE_STORAGE_BACKEND", "filesystem") or "filesystem"
        ).lower()
        if backend == "filesystem":
            fallback = settings.BASE_DIR / "private-coach-media"
            root = Path(location or getattr(settings, "COACH_RESUME_PRIVATE_MEDIA_ROOT", fallback)).resolve()
            media_root = Path(settings.MEDIA_ROOT).resolve()
            try:
                root.relative_to(media_root)
            except ValueError:
                pass
            else:
                raise ImproperlyConfigured("Private coach resume storage must be outside MEDIA_ROOT.")
            self._backend = FileSystemStorage(
                location=root,
                base_url=None,
            )
            self._remote = False
            return

        if backend != "s3":
            raise ImproperlyConfigured(
                "COACH_RESUME_PRIVATE_STORAGE_BACKEND must be filesystem or s3."
            )
        try:
            from storages.backends.s3boto3 import S3Boto3Storage
        except ImportError as exc:
            raise ImproperlyConfigured(
                "django-storages and boto3 are required for private coach resume storage."
            ) from exc

        bucket = str(getattr(settings, "COACH_RESUME_PRIVATE_S3_BUCKET", "") or "").strip()
        access_key = str(getattr(settings, "COACH_RESUME_PRIVATE_S3_ACCESS_KEY", "") or "").strip()
        secret_key = str(getattr(settings, "COACH_RESUME_PRIVATE_S3_SECRET_KEY", "") or "").strip()
        if not bucket or not access_key or not secret_key:
            raise ImproperlyConfigured(
                "Private coach resume bucket and credentials must be configured."
            )
        self._backend = S3Boto3Storage(
            bucket_name=bucket,
            access_key=access_key,
            secret_key=secret_key,
            endpoint_url=getattr(settings, "COACH_RESUME_PRIVATE_S3_ENDPOINT", "") or None,
            region_name=getattr(settings, "COACH_RESUME_PRIVATE_S3_REGION", "us-east-1"),
            default_acl="private",
            querystring_auth=True,
            file_overwrite=False,
            custom_domain=None,
            location="",
        )
        self._remote = True

    def _open(self, name, mode="rb"):
        normalized = str(name).replace("\\", "/")
        if normalized.startswith("coach_applications/resumes/") and not self._backend.exists(name):
            from django.core.files.storage import default_storage

            fetch_remote = getattr(default_storage, "fetch_remote_to_local", None)
            if callable(fetch_remote):
                fetch_remote(name)
            return default_storage.open(name, mode)
        try:
            return self._backend.open(name, mode)
        except FileNotFoundError:
            if normalized.startswith("coach_applications/resumes/"):
                # Keep admin downloads available during the one-time migration.
                from django.core.files.storage import default_storage

                fetch_remote = getattr(default_storage, "fetch_remote_to_local", None)
                if callable(fetch_remote):
                    fetch_remote(name)
                return default_storage.open(name, mode)
            raise

    def _save(self, name, content):
        return self._backend.save(name, content)

    def delete(self, name):
        if str(name).replace("\\", "/").startswith("coach_applications/resumes/"):
            # django-cleanup may encounter an old public reference before the
            # migration command has moved it. ResilientMediaStorage protects
            # shared files by checking remaining database references.
            from django.core.files.storage import default_storage

            default_storage.delete(name)
        return self._backend.delete(name)

    def exists(self, name):
        return self._backend.exists(name)

    def size(self, name):
        return self._backend.size(name)

    def path(self, name):
        if self._remote:
            raise NotImplementedError("Private coach resume files have no local filesystem path.")
        return self._backend.path(name)

    def url(self, name):
        raise ValueError("Coach application resumes do not have public URLs.")


private_coach_resume_storage = PrivateCoachResumeStorage()
