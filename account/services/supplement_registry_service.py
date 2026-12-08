from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass

import requests
from django.db import transaction
from django.utils import timezone
from lxml import etree, html

from account.models import SupplementBrand, SupplementBrandProduct, SupplementRegistrySync

logger = logging.getLogger(__name__)


class SupplementRegistryError(RuntimeError):
    pass


@dataclass(frozen=True)
class RegistrySnapshot:
    month: str
    products: tuple[tuple[str, str], ...]
    content_hash: str


class SupplementRegistrySyncService:
    """Import the current brand/product names from Informed Sport's public list."""

    SOURCE_URL = "https://sport.wetestyoutrust.com/node/144"
    MIN_EXPECTED_PRODUCTS = 100
    MIN_RETAINED_RATIO = 0.7
    REQUEST_TIMEOUT = (10, 45)

    @classmethod
    def fetch_snapshot(cls) -> RegistrySnapshot:
        try:
            response = requests.get(
                cls.SOURCE_URL,
                headers={"User-Agent": "EgoFit supplement registry updater/1.0"},
                timeout=cls.REQUEST_TIMEOUT,
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            raise SupplementRegistryError("دریافت فهرست رسمی Informed Sport ناموفق بود.") from exc
        return cls.parse_snapshot(response.content)

    @classmethod
    def parse_snapshot(cls, content: bytes | str) -> RegistrySnapshot:
        try:
            document = html.fromstring(content)
        except (TypeError, ValueError, etree.ParserError) as exc:
            raise SupplementRegistryError("محتوای فهرست رسمی قابل‌خواندن نیست.") from exc

        views = document.xpath(
            '//div[contains(concat(" ", normalize-space(@class), " "), " grid-3-column-product-list ")]'
        )
        if not views:
            raise SupplementRegistryError("ساختار فهرست برندها در منبع رسمی پیدا نشد.")

        month_parts = views[0].xpath(".//header[1]//h3[1]//text()")
        month = cls._clean_text(" ".join(month_parts))
        if not month or not re.fullmatch(r"[A-Za-z]+-\d{4}", month):
            raise SupplementRegistryError("نسخهٔ ماهانهٔ فهرست رسمی قابل‌شناسایی نیست.")

        products: set[tuple[str, str]] = set()
        for card in views[0].xpath('.//div[contains(concat(" ", normalize-space(@class), " "), " grid-item-wrapper ")]'):
            brand = cls._clean_text(" ".join(card.xpath(".//h4[1]//text()")))
            if not brand:
                continue
            for product_node in card.xpath('.//*[contains(concat(" ", normalize-space(@class), " "), " views-field-title ")]'):
                product = cls._clean_text(" ".join(product_node.xpath(".//text()")))
                if product:
                    products.add((brand, product))

        if len(products) < cls.MIN_EXPECTED_PRODUCTS:
            raise SupplementRegistryError(
                "فهرست رسمی ناقص به‌نظر می‌رسد؛ تعداد محصول‌های استخراج‌شده کمتر از حد ایمن است."
            )

        ordered = tuple(sorted(products, key=lambda row: (row[0].casefold(), row[1].casefold())))
        canonical = month + "\n" + "\n".join(f"{brand}\t{name}" for brand, name in ordered)
        return RegistrySnapshot(
            month=month,
            products=ordered,
            content_hash=hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        )

    @staticmethod
    def _clean_text(value: str) -> str:
        return " ".join((value or "").split()).strip()

    @classmethod
    def sync(cls, *, snapshot: RegistrySnapshot | None = None) -> dict:
        started_at = timezone.now()
        run = SupplementRegistrySync.objects.create(
            source_url=cls.SOURCE_URL,
            status=SupplementRegistrySync.Status.FAILED,
            started_at=started_at,
        )
        try:
            snapshot = snapshot or cls.fetch_snapshot()
            previous = SupplementRegistrySync.objects.filter(
                status=SupplementRegistrySync.Status.SUCCESS
            ).order_by("-started_at", "-pk").first()
            minimum = cls.MIN_EXPECTED_PRODUCTS
            if previous:
                minimum = max(minimum, int(previous.product_count * cls.MIN_RETAINED_RATIO))
            if len(snapshot.products) < minimum:
                raise SupplementRegistryError(
                    "فهرست تازه نسبت به آخرین دریافت موفق ناقص به‌نظر می‌رسد؛ داده‌ها تغییر نکردند."
                )

            with transaction.atomic():
                summary = cls._apply_snapshot(snapshot, started_at=started_at)
                run.status = SupplementRegistrySync.Status.SUCCESS
                run.source_month = snapshot.month
                run.content_hash = snapshot.content_hash
                run.brand_count = summary["brand_count"]
                run.product_count = summary["product_count"]
                run.new_product_count = summary["new_product_count"]
                run.stale_product_count = summary["stale_product_count"]
                run.finished_at = timezone.now()
                run.save(update_fields=(
                    "status", "source_month", "content_hash", "brand_count", "product_count",
                    "new_product_count", "stale_product_count", "finished_at",
                ))
            return {**summary, "source_month": snapshot.month, "content_hash": snapshot.content_hash}
        except Exception as exc:
            run.error_message = str(exc)[:4000]
            run.finished_at = timezone.now()
            run.save(update_fields=("error_message", "finished_at"))
            logger.exception("Informed Sport product list synchronization failed.")
            if isinstance(exc, SupplementRegistryError):
                raise
            raise SupplementRegistryError("همگام‌سازی فهرست رسمی انجام نشد.") from exc

    @classmethod
    @transaction.atomic
    def _apply_snapshot(cls, snapshot: RegistrySnapshot, *, started_at):
        brands_in_source = sorted({brand for brand, _name in snapshot.products})
        SupplementBrand.objects.bulk_create(
            [SupplementBrand(name=name) for name in brands_in_source],
            ignore_conflicts=True,
        )
        brand_ids = dict(
            SupplementBrand.objects.filter(name__in=brands_in_source).values_list("name", "pk")
        )
        source_existing = {
            (product.brand_id, product.name_en): product
            for product in SupplementBrandProduct.objects.select_related("brand").filter(
                source_url=cls.SOURCE_URL
            )
        }
        existing = {
            (product.brand_id, product.name_en): product
            for product in SupplementBrandProduct.objects.select_related("brand").filter(
                brand__name__in=brands_in_source
            )
        }

        source_keys = set()
        new_products = []
        updated_products = []
        for brand_name, product_name in snapshot.products:
            brand_id = brand_ids[brand_name]
            key = (brand_id, product_name)
            source_keys.add(key)
            product = existing.get(key)
            if product is None:
                new_products.append(SupplementBrandProduct(
                    brand_id=brand_id,
                    name_en=product_name,
                    registry_status=SupplementBrandProduct.RegistryStatus.PENDING,
                    registry_month=snapshot.month,
                    last_seen_at=started_at,
                    source_url=cls.SOURCE_URL,
                ))
                continue
            product.registry_month = snapshot.month
            product.last_seen_at = started_at
            product.source_url = cls.SOURCE_URL
            product.updated_at = started_at
            if product.registry_status == SupplementBrandProduct.RegistryStatus.STALE:
                product.registry_status = SupplementBrandProduct.RegistryStatus.PENDING
                product.reviewed_by = None
                product.reviewed_at = None
            updated_products.append(product)

        if new_products:
            SupplementBrandProduct.objects.bulk_create(new_products, ignore_conflicts=True)
        if updated_products:
            SupplementBrandProduct.objects.bulk_update(
                updated_products,
                ("registry_month", "last_seen_at", "source_url", "registry_status", "reviewed_by", "reviewed_at", "updated_at"),
                batch_size=500,
            )

        stale_products = []
        for product in source_existing.values():
            if (product.brand_id, product.name_en) in source_keys:
                continue
            if product.registry_status != SupplementBrandProduct.RegistryStatus.STALE:
                product.registry_status = SupplementBrandProduct.RegistryStatus.STALE
                product.reviewed_by = None
                product.reviewed_at = None
                product.updated_at = started_at
                stale_products.append(product)
        if stale_products:
            SupplementBrandProduct.objects.bulk_update(
                stale_products,
                ("registry_status", "reviewed_by", "reviewed_at", "updated_at"),
                batch_size=500,
            )

        return {
            "brand_count": len(brands_in_source),
            "product_count": len(snapshot.products),
            "new_product_count": len(new_products),
            "stale_product_count": len(stale_products),
        }
