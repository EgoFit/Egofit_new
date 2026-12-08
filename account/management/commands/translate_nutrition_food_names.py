from __future__ import annotations

import re
import time
import unicodedata
from collections import Counter

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from account.models import NutritionFoodItem
from account.services.nutrition_food_import_service import (
    NutritionFoodImportService,
    NutritionProviderError,
)


PERSIAN_CHARACTERS = re.compile(r"[\u0600-\u06FF\uFB50-\uFDFF\uFE70-\uFEFF]")
MAX_BATCH_CHARACTERS = 260


class Command(BaseCommand):
    help = "Translate imported nutrition-food names into Persian and save them to MySQL."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Translate and check for name conflicts without writing to the database.",
        )

    def handle(self, *args, **options):
        if "mysql" not in connection.settings_dict["ENGINE"]:
            raise CommandError("This translation command is intended for the configured MySQL database.")

        records = list(
            NutritionFoodItem.objects.filter(source=NutritionFoodItem.Source.IMPORT)
            .exclude(name_en="")
            .order_by("pk")
        )
        records = [record for record in records if not PERSIAN_CHARACTERS.search(record.name or "")]
        if not records:
            self.stdout.write(self.style.SUCCESS("No imported food names need Persian translation."))
            return

        self.stdout.write(f"Translating {len(records)} imported food names to Persian.")
        translated_by_id = self._translate_records(records)
        self._disambiguate_serving_basis(records, translated_by_id)
        conflicts = self._find_conflicts(records, translated_by_id)
        if conflicts:
            preview = "\n".join(f"- {value}" for value in conflicts[:20])
            raise CommandError(
                f"{len(conflicts)} translated names conflict with another library name; "
                f"nothing was saved. Conflicts:\n{preview}"
            )

        if options["dry_run"]:
            self.stdout.write(
                self.style.SUCCESS(
                    f"Dry run complete: {len(translated_by_id)} Persian names ready; no database changes made."
                )
            )
            return

        expected = {record.pk: (record.name, record.name_en) for record in records}
        with transaction.atomic():
            locked_records = list(
                NutritionFoodItem.objects.select_for_update()
                .filter(pk__in=expected)
                .order_by("pk")
            )
            if len(locked_records) != len(expected):
                raise CommandError("The imported food library changed during translation; nothing was saved.")
            if any(
                (record.name, record.name_en) != expected[record.pk]
                for record in locked_records
            ):
                raise CommandError("A food name changed during translation; nothing was saved.")

            conflicts = self._find_conflicts(locked_records, translated_by_id)
            if conflicts:
                preview = "\n".join(f"- {value}" for value in conflicts[:20])
                raise CommandError(
                    f"{len(conflicts)} translated names now conflict with another library name; "
                    f"nothing was saved. Conflicts:\n{preview}"
                )

            for record in locked_records:
                record.name = translated_by_id[record.pk]
            NutritionFoodItem.objects.bulk_update(locked_records, ["name"], batch_size=100)

        self.stdout.write(self.style.SUCCESS(f"Saved {len(locked_records)} Persian food names to MySQL."))

    def _translate_records(self, records):
        translated_by_id = {}
        batches = list(self._batches(records))
        for batch_index, batch in enumerate(batches, start=1):
            source_text = "\n".join(record.name_en.strip() for record in batch)
            try:
                result = NutritionFoodImportService.translate_to_persian(source_text)
            except NutritionProviderError as exc:
                raise CommandError(
                    f"Translation stopped before saving any names (service status {exc.status_code})."
                ) from None

            translated_lines = [line.strip() for line in result.splitlines() if line.strip()]
            if len(translated_lines) != len(batch):
                raise CommandError(
                    "Google Translate changed the batch line count; no names were saved. "
                    "Retry with a smaller batch after checking the translation service."
                )
            for record, translated_name in zip(batch, translated_lines):
                if not PERSIAN_CHARACTERS.search(translated_name):
                    raise CommandError(
                        f"Translation for food record {record.pk} did not contain Persian text; "
                        "nothing was saved."
                    )
                if len(translated_name) > NutritionFoodItem._meta.get_field("name").max_length:
                    raise CommandError(
                        f"Translation for food record {record.pk} exceeds the name field limit; "
                        "nothing was saved."
                    )
                translated_by_id[record.pk] = translated_name

            self.stdout.write(f"Translated batch {batch_index}/{len(batches)} ({len(translated_by_id)} names).")
            if batch_index < len(batches):
                time.sleep(0.25)
        return translated_by_id

    @staticmethod
    def _batches(records):
        batch = []
        character_count = 0
        for record in records:
            name = record.name_en.strip()
            if batch and character_count + len(name) + 1 > MAX_BATCH_CHARACTERS:
                yield batch
                batch = []
                character_count = 0
            batch.append(record)
            character_count += len(name) + (1 if len(batch) > 1 else 0)
        if batch:
            yield batch

    @staticmethod
    def _find_conflicts(records, translated_by_id):
        record_ids = [record.pk for record in records]
        translated_names = [translated_by_id[record_id] for record_id in record_ids]
        normalized_names = [unicodedata.normalize("NFKC", name).casefold().strip() for name in translated_names]
        duplicate_counts = Counter(normalized_names)
        conflicts = []

        for record, normalized_name in zip(records, normalized_names):
            if duplicate_counts[normalized_name] > 1:
                conflicts.append(
                    f"record #{record.pk} ({record.name_en}) translates to duplicate "
                    f"«{translated_by_id[record.pk]}»"
                )

        existing = NutritionFoodItem.objects.exclude(pk__in=record_ids).filter(
            name__in=set(translated_names)
        )
        for record in records:
            translated_name = translated_by_id[record.pk]
            matching = existing.filter(name=translated_name).values_list("pk", "name")
            for existing_id, existing_name in matching:
                conflicts.append(
                    f"record #{record.pk} ({record.name_en}) translates to «{translated_name}», "
                    f"already used by record #{existing_id} («{existing_name}»)"
                )
        return conflicts

    @staticmethod
    def _disambiguate_serving_basis(records, translated_by_id):
        """Distinguish a 100 g import from an existing item stored per serving."""
        record_ids = [record.pk for record in records]
        names = {translated_by_id[record.pk] for record in records}
        existing_rows = NutritionFoodItem.objects.exclude(pk__in=record_ids).filter(
            name__in=names
        ).values_list("name", "serving_description", "serving_grams")
        existing_by_name = {}
        for name, description, grams in existing_rows:
            key = unicodedata.normalize("NFKC", name).casefold().strip()
            existing_by_name.setdefault(key, []).append((description, grams))

        for record in records:
            translated_name = translated_by_id[record.pk]
            key = unicodedata.normalize("NFKC", translated_name).casefold().strip()
            matches = existing_by_name.get(key, [])
            if not matches or not _is_100_gram_basis(
                record.serving_description, record.serving_grams
            ):
                continue
            if any(_is_100_gram_basis(description, grams) for description, grams in matches):
                continue

            qualified_name = f"{translated_name} (مبنای ۱۰۰ گرم)"
            if len(qualified_name) <= NutritionFoodItem._meta.get_field("name").max_length:
                translated_by_id[record.pk] = qualified_name


def _is_100_gram_basis(description, grams=None):
    if grams is not None and str(grams) == "100.0":
        return True
    text = unicodedata.normalize("NFKC", str(description or "")).casefold()
    text = text.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
    return bool(re.search(r"(?:^|\s)100\s*(?:g|grams?|گرم)(?:\b|$)", text))
