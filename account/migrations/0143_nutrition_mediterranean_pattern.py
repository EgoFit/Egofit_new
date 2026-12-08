from django.db import migrations, models
from django.utils.translation import gettext_lazy as _


MEDITERRANEAN_STARTER_FOODS = (
    "ماست یونانی کم‌چرب",
    "ماهی سالمون یا قزل‌آلا",
    "عدس پخته",
    "نخود پخته",
    "سبزیجات برگ‌دار و سالاد",
    "بادام",
    "روغن زیتون",
)


def tag_mediterranean_starter_foods(apps, schema_editor):
    NutritionFoodItem = apps.get_model("account", "NutritionFoodItem")
    for food in NutritionFoodItem.objects.filter(
        name__in=MEDITERRANEAN_STARTER_FOODS,
        is_active=True,
        is_reviewed=True,
    ):
        patterns = list(food.dietary_patterns or [])
        if "mediterranean" not in patterns:
            patterns.append("mediterranean")
            food.dietary_patterns = patterns
            food.save(update_fields=["dietary_patterns"])


def untag_mediterranean_starter_foods(apps, schema_editor):
    NutritionFoodItem = apps.get_model("account", "NutritionFoodItem")
    for food in NutritionFoodItem.objects.filter(name__in=MEDITERRANEAN_STARTER_FOODS):
        patterns = list(food.dietary_patterns or [])
        if "mediterranean" in patterns:
            food.dietary_patterns = [value for value in patterns if value != "mediterranean"]
            food.save(update_fields=["dietary_patterns"])


class Migration(migrations.Migration):
    dependencies = [
        ("account", "0142_nutritionpreferenceprofile_fasting_protocol_and_more"),
    ]

    operations = [
        migrations.AlterField(
            model_name="nutritionpreferenceprofile",
            name="goal",
            field=models.CharField(
                blank=True,
                choices=[
                    ("general", _("سلامت عمومی")),
                    ("performance", _("عملکرد ورزشی")),
                    ("muscle_gain", _("عضله‌سازی")),
                    ("body_composition", _("ترکیب بدنی")),
                    ("habits", _("بهبود عادت‌های غذایی")),
                ],
                default="",
                max_length=24,
                verbose_name=_("هدف غذایی"),
            ),
        ),
        migrations.AlterField(
            model_name="nutritionpreferenceprofile",
            name="dietary_pattern",
            field=models.CharField(
                blank=True,
                choices=[
                    ("none", _("بدون الگوی خاص")),
                    ("omnivore", _("همه‌چیزخوار")),
                    ("vegetarian", _("گیاه‌خواری")),
                    ("vegan", _("وگان")),
                    ("pescatarian", _("پسکتارین")),
                    ("ketogenic", _("کتوژنیک")),
                    ("mediterranean", _("مدیترانه‌ای")),
                    ("other", _("سایر")),
                ],
                default="",
                max_length=20,
                verbose_name=_("الگوی غذایی"),
            ),
        ),
        migrations.RunPython(tag_mediterranean_starter_foods, untag_mediterranean_starter_foods),
    ]
