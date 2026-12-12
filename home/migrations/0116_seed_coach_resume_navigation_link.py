from django.db import migrations


def seed_coach_resume_link(apps, schema_editor):
    NavigationLink = apps.get_model("home", "NavigationLink")
    link, _ = NavigationLink.objects.get_or_create(
        url="/coaches/",
        defaults={
            "label_fa": "رزومه مربیان",
            "label_en": "Coach resumes",
            "sort_order": 90,
        },
    )
    changed = []
    if not link.label_fa:
        link.label_fa = "رزومه مربیان"
        changed.append("label_fa")
    if not link.label_en:
        link.label_en = "Coach resumes"
        changed.append("label_en")
    if changed:
        link.save(update_fields=changed)


class Migration(migrations.Migration):
    dependencies = [
        ("home", "0115_refill_empty_persian_translations"),
    ]

    operations = [
        migrations.RunPython(seed_coach_resume_link, migrations.RunPython.noop),
    ]
