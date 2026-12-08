from __future__ import annotations

import logging
from datetime import timedelta

from django.utils import timezone

from account.models import SupplementRegistrySync
from sport_shop.task_queue import shared_task

from account.services.supplement_registry_service import SupplementRegistrySyncService


logger = logging.getLogger(__name__)


@shared_task(name="account.sync_informed_sport_registry")
def sync_informed_sport_registry() -> dict:
    """Refresh the public Informed Sport brand/product list once per week."""
    latest_success = SupplementRegistrySync.objects.filter(
        status=SupplementRegistrySync.Status.SUCCESS,
        finished_at__isnull=False,
    ).order_by("-finished_at", "-pk").first()
    if latest_success and latest_success.finished_at > timezone.now() - timedelta(days=7):
        return {"skipped": "weekly refresh is not due", "last_success_at": latest_success.finished_at.isoformat()}
    try:
        result = SupplementRegistrySyncService.sync()
    except Exception:
        logger.exception("Scheduled Informed Sport product registry synchronization failed.")
        raise
    logger.info(
        "Informed Sport registry refreshed: month=%s products=%s new=%s stale=%s",
        result["source_month"],
        result["product_count"],
        result["new_product_count"],
        result["stale_product_count"],
    )
    return result
