"""Mark fully-evidenced AIS group-A supplements as scientifically reviewed.

Migration 0155 filled the evidence and safety fields for every catalogue item.
Items in AIS group A whose six review fields are all populated can now be
flipped to ``is_reviewed=True``, which enables them for the automated
recommendation pipeline (auto-suggest filters require a reviewed, group-A item
with complete safety data).

The migration only touches items that are not already reviewed, so it is
idempotent and never overwrites a manual reviewer decision.
"""

from django.db import migrations
from django.utils import timezone


REQUIRED_REVIEW_FIELDS = (
    "evidence_summary",
    "evidence_sources",
    "safety_notes",
    "contraindications",
    "drug_interactions",
    "product_verification",
)


def review_group_a(apps, schema_editor):
    Supplement = apps.get_model("account", "SupplementCatalogItem")
    database = schema_editor.connection.alias

    queryset = Supplement.objects.using(database).filter(
        ais_group="a",
        is_reviewed=False,
    )
    for field in REQUIRED_REVIEW_FIELDS:
        queryset = queryset.exclude(**{field: ""})

    now = timezone.now()
    queryset.update(is_reviewed=True, reviewed_at=now)


class Migration(migrations.Migration):
    dependencies = [
        ("account", "0155_enrich_supplement_evidence"),
    ]

    operations = [
        migrations.RunPython(review_group_a, migrations.RunPython.noop),
    ]
