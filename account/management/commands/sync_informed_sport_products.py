from django.core.management.base import BaseCommand, CommandError

from account.services.supplement_registry_service import (
    SupplementRegistryError,
    SupplementRegistrySyncService,
)


class Command(BaseCommand):
    help = "Synchronize brand and product names from the Informed Sport public list."

    def handle(self, *args, **options):
        try:
            result = SupplementRegistrySyncService.sync()
        except SupplementRegistryError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(
            "Informed Sport %(month)s: %(products)s products, %(new)s new, %(stale)s stale."
            % {
                "month": result["source_month"],
                "products": result["product_count"],
                "new": result["new_product_count"],
                "stale": result["stale_product_count"],
            }
        ))
