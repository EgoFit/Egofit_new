import account.private_storage
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def create_existing_coach_profiles(apps, schema_editor):
    User = apps.get_model("account", "User")
    ResumeProfile = apps.get_model("account", "CoachResumeProfile")
    for user_id in User.objects.filter(is_coach=True).values_list("pk", flat=True).iterator():
        ResumeProfile.objects.get_or_create(user_id=user_id)


class Migration(migrations.Migration):
    dependencies = [
        ("account", "0147_coachrequest_arm_flexed_left_cm_and_more"),
    ]

    operations = [
        migrations.CreateModel(
            name="CoachResumeProfile",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("specialties", models.CharField(blank=True, max_length=255, verbose_name="تخصص‌ها")),
                ("experience_years", models.PositiveSmallIntegerField(blank=True, null=True, verbose_name="سابقه (سال)")),
                ("training_approach", models.TextField(blank=True, verbose_name="رویکرد تمرینی")),
                ("website_url", models.URLField(blank=True, verbose_name="وب‌سایت عمومی")),
                ("linkedin_url", models.URLField(blank=True, verbose_name="لینک LinkedIn")),
                ("telegram_url", models.URLField(blank=True, verbose_name="لینک Telegram")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="آخرین به‌روزرسانی")),
                ("user", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="public_resume", to=settings.AUTH_USER_MODEL, verbose_name="مربی")),
            ],
            options={
                "verbose_name": "رزومه عمومی مربی",
                "verbose_name_plural": "رزومه‌های عمومی مربیان",
                "ordering": ("user__fullname", "pk"),
            },
        ),
        migrations.CreateModel(
            name="CoachResumeEntry",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("kind", models.CharField(choices=[("education", "تحصیلات"), ("experience", "سوابق کاری"), ("certification", "گواهی‌ها و مدارک"), ("achievement", "دستاوردها")], max_length=20, verbose_name="دسته")),
                ("title", models.CharField(max_length=160, verbose_name="عنوان")),
                ("organization", models.CharField(blank=True, max_length=160, verbose_name="مجموعه یا برگزارکننده")),
                ("period_label", models.CharField(blank=True, max_length=80, verbose_name="بازه زمانی")),
                ("description", models.TextField(blank=True, verbose_name="توضیحات")),
                ("sort_order", models.PositiveIntegerField(default=0, verbose_name="ترتیب نمایش")),
                ("profile", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="entries", to="account.coachresumeprofile", verbose_name="رزومه مربی")),
            ],
            options={
                "verbose_name": "سابقه رزومه مربی",
                "verbose_name_plural": "سوابق رزومه مربیان",
                "ordering": ("sort_order", "pk"),
            },
        ),
        migrations.AlterField(
            model_name="coachapplication",
            name="resume",
            field=models.FileField(blank=True, null=True, storage=account.private_storage.PrivateCoachResumeStorage(), upload_to="coach-resumes/", verbose_name="رزومه"),
        ),
        migrations.RunPython(create_existing_coach_profiles, migrations.RunPython.noop),
    ]
