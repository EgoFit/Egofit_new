from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from account.models import NutritionFoodItem
from account.services.ooma_food_import_service import (
    DEFAULT_DELAY_SECONDS,
    GROUPS,
    OomaFoodImportError,
    OomaPageFetchError,
    OomaFoodImportService,
)


class Command(BaseCommand):
    help = "Import public Ooma nutrition data into the reviewable food library."

    def add_arguments(self, parser):
        parser.add_argument(
            "--groups",
            default="",
            help="Comma-separated group keys to import (default: all configured groups).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Fetch and prepare records without writing them to MySQL.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=0,
            help="Maximum number of new food variants to prepare (0 means no limit).",
        )
        parser.add_argument(
            "--delay",
            type=float,
            default=DEFAULT_DELAY_SECONDS,
            help="Seconds to wait between requests to ooma.org.",
        )

    def handle(self, *args, **options):
        if "mysql" not in connection.settings_dict["ENGINE"]:
            raise CommandError("This import command is intended for the configured MySQL database.")

        groups = self._resolve_groups(options["groups"])
        limit = max(options["limit"], 0)
        delay = max(options["delay"], 0.0)
        dry_run = options["dry_run"]

        initial_count = NutritionFoodItem.objects.count()
        existing_names = {
            OomaFoodImportService.normalize_identity(value)
            for value in NutritionFoodItem.objects.values_list("name", flat=True)
            if value
        }
        existing_ids = {
            OomaFoodImportService.normalize_identity(value)
            for value in NutritionFoodItem.objects.filter(external_source="ooma").values_list(
                "external_record_id", flat=True
            )
            if value
        }

        candidates = self._collect_candidates(groups, delay=delay)
        payloads: list[dict] = []
        skipped_existing = 0
        skipped_incomplete = 0
        fetch_failed = 0
        failed = 0
        imported_at = timezone.now()

        for food in candidates:
            if limit and len(payloads) >= limit:
                break
            slug = food["slug"]
            name = food["name"]
            slug_key = OomaFoodImportService.normalize_identity(slug)
            if slug_key in existing_ids or OomaFoodImportService.normalize_identity(name) in existing_names:
                skipped_existing += 1
                continue

            group = self._choose_group(food)
            group = self._refine_group(group, name)
            try:
                variants = OomaFoodImportService.build_food_variants(
                    name=name, slug=slug, group=group, delay=delay
                )
            except OomaPageFetchError as exc:
                fetch_failed += 1
                self.stderr.write(self.style.WARNING(f"  unreachable {name}: {exc}"))
                continue
            except OomaFoodImportError as exc:
                skipped_incomplete += 1
                self.stderr.write(self.style.WARNING(f"  skipped incomplete {name}: {exc}"))
                continue
            except Exception as exc:  # keep a malformed page from stopping the remaining import
                failed += 1
                self.stderr.write(self.style.WARNING(f"  failed {name}: {exc}"))
                continue

            for payload in variants:
                if limit and len(payloads) >= limit:
                    break
                name_key = OomaFoodImportService.normalize_identity(payload["name"])
                record_key = OomaFoodImportService.normalize_identity(payload["external_record_id"])
                if name_key in existing_names or record_key in existing_ids:
                    skipped_existing += 1
                    continue
                payload["source_imported_at"] = imported_at
                payload["reviewed_at"] = None
                payloads.append(payload)
                existing_names.add(name_key)
                existing_ids.add(record_key)

        if dry_run:
            self._write_summary(
                payloads, skipped_existing, skipped_incomplete, fetch_failed, failed, dry_run=True
            )
            return

        candidate_ids = [payload["external_record_id"] for payload in payloads]
        before_write = NutritionFoodItem.objects.filter(
            external_source="ooma", external_record_id__in=candidate_ids
        ).count() if candidate_ids else 0
        if payloads:
            with transaction.atomic():
                NutritionFoodItem.objects.bulk_create(
                    [NutritionFoodItem(**payload) for payload in payloads],
                    batch_size=100,
                    ignore_conflicts=True,
                )

        written_count = max(
            NutritionFoodItem.objects.filter(
                external_source="ooma", external_record_id__in=candidate_ids
            ).count() - before_write,
            0,
        ) if candidate_ids else 0
        final_count = NutritionFoodItem.objects.count()
        self._write_summary(
            payloads, skipped_existing, skipped_incomplete, fetch_failed, failed,
            dry_run=False, written_count=written_count,
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Food library now contains {final_count} records "
                f"({max(final_count - initial_count, 0)} added; {written_count} new Ooma rows)."
            )
        )

    def _collect_candidates(self, groups, *, delay):
        records: dict[str, dict] = {}
        for group in groups:
            try:
                foods = OomaFoodImportService.fetch_group(group, delay=delay)
            except OomaFoodImportError as exc:
                self.stderr.write(self.style.WARNING(f"[{group['label']}] group fetch failed: {exc}"))
                continue
            self.stdout.write(f"[{group['label']}] {len(foods)} foods listed.")
            for food in foods:
                slug_key = OomaFoodImportService.normalize_identity(food["slug"])
                record = records.setdefault(
                    slug_key,
                    {"name": food["name"], "slug": food["slug"], "groups": []},
                )
                if all(item["key"] != group["key"] for item in record["groups"]):
                    record["groups"].append(group)
        self.stdout.write(f"Unique Ooma detail pages across selected groups: {len(records)}.")
        return list(records.values())

    @staticmethod
    def _choose_group(food):
        by_key = {group["key"]: group for group in food["groups"]}
        name_key = OomaFoodImportService.normalize_identity(food["name"])
        if "meats" in by_key and any(token in name_key for token in ("گوشت", "ماهی", "اردک", "مرغ", "استیک", "چربی خوک")):
            return by_key["meats"]
        if "cereals" in by_key and "ارزن" in name_key:
            return by_key["cereals"]
        for key in ("meats", "beverages", "cereals", "legumes", "nuts", "dairy", "dried_fruits"):
            if key in by_key:
                return by_key[key]
        return food["groups"][0]

    @staticmethod
    def _refine_group(group, name):
        if "چربی خوک" not in OomaFoodImportService.normalize_identity(name):
            return group
        refined = dict(group)
        refined.update({
            "category": NutritionFoodItem.Category.FAT,
            "plan_role": NutritionFoodItem.PlanRole.FAT,
            "meal_slots": ["lunch", "dinner"],
        })
        return refined

    def _write_summary(
        self, payloads, skipped_existing, skipped_incomplete, fetch_failed, failed,
        *, dry_run, written_count=None,
    ):
        action = "ready" if dry_run else "written"
        self.stdout.write(
            f"ooma import {action}: {len(payloads)} rows; "
            f"already in library={skipped_existing}, "
            f"incomplete={skipped_incomplete}, "
            f"unreachable={fetch_failed}, failed={failed}."
        )
        if written_count is not None:
            self.stdout.write(f"Actually inserted: {written_count} rows.")
        if dry_run:
            for payload in payloads[:12]:
                self.stdout.write(
                    f"  {payload['name']} | {payload['calories_kcal']} kcal | "
                    f"protein {payload['protein_g']} g | {payload['external_data_type']}"
                )

    @staticmethod
    def _resolve_groups(raw: str) -> tuple[dict, ...]:
        keys = [value.strip() for value in (raw or "").split(",") if value.strip()]
        if not keys:
            return GROUPS
        wanted = set(keys)
        selected = tuple(group for group in GROUPS if group["key"] in wanted)
        missing = wanted - {group["key"] for group in selected}
        if missing:
            raise CommandError(
                "Unknown group key(s): "
                + ", ".join(sorted(missing))
                + ". Valid keys: "
                + ", ".join(group["key"] for group in GROUPS)
            )
        return selected
