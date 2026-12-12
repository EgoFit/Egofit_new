from __future__ import annotations

import hashlib
from pathlib import PurePosixPath

from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand, CommandError

from account.models import CoachApplication
from account.private_storage import private_coach_resume_storage


LEGACY_PREFIX = "coach_applications/resumes/"
PRIVATE_PREFIX = "coach-resumes/"


def _digest(storage, name):
    digest = hashlib.sha256()
    with storage.open(name, "rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class Command(BaseCommand):
    help = "Copy existing coach application PDFs to private storage and remove their public copies."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="List legacy files without moving them.")

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        applications = list(
            CoachApplication.objects.exclude(resume="")
            .exclude(resume__isnull=True)
            .only("pk", "resume")
            .order_by("pk")
        )
        legacy = [item for item in applications if (item.resume.name or "").startswith(LEGACY_PREFIX)]
        if not legacy:
            self.stdout.write(self.style.SUCCESS("No legacy public coach resumes remain."))
            return

        if dry_run:
            self.stdout.write(
                f"Dry run: found {len(legacy)} legacy public file reference(s) to migrate."
            )
            return

        fetch_remote = getattr(default_storage, "fetch_remote_to_local", None)
        legacy_names = set()
        migrated = 0
        for application in legacy:
            old_name = application.resume.name
            legacy_names.add(old_name)
            if callable(fetch_remote):
                if not fetch_remote(old_name):
                    raise CommandError(f"Could not retrieve legacy resume for application #{application.pk}.")
            if not default_storage.exists(old_name):
                raise CommandError(f"Legacy resume is missing for application #{application.pk}.")

            source_digest = _digest(default_storage, old_name)
            basename = PurePosixPath(old_name.replace("\\", "/")).name or f"resume-{application.pk}.pdf"
            target_name = f"{PRIVATE_PREFIX}{basename}"
            if private_coach_resume_storage.exists(target_name):
                if _digest(private_coach_resume_storage, target_name) != source_digest:
                    target_name = private_coach_resume_storage.get_available_name(target_name)
                    with default_storage.open(old_name, "rb") as source:
                        target_name = private_coach_resume_storage.save(target_name, source)
            else:
                with default_storage.open(old_name, "rb") as source:
                    target_name = private_coach_resume_storage.save(target_name, source)

            if _digest(private_coach_resume_storage, target_name) != source_digest:
                private_coach_resume_storage.delete(target_name)
                raise CommandError(f"Private copy verification failed for application #{application.pk}.")

            updated = CoachApplication.objects.filter(pk=application.pk, resume=old_name).update(resume=target_name)
            if updated:
                migrated += 1
            else:
                self.stderr.write(self.style.WARNING(f"Application #{application.pk} changed during migration; leaving both copies."))

        for old_name in legacy_names:
            default_storage.delete(old_name)

        self.stdout.write(self.style.SUCCESS(f"Migrated {migrated} coach resume reference(s) to private storage."))
