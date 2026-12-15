from decimal import Decimal

from django.db import migrations, models
import django.core.validators


METHOD_NOTES = {
    "pyramid": "Pyramid: وزنه از سبک به سنگین و سپس دوباره از سنگین به سبک تغییر کند.",
    "reverse_pyramid": "Reverse Pyramid: وزنه از سنگین به سبک و سپس دوباره از سبک به سنگین تغییر کند.",
    "21_reps": "21 Reps: ۷ تکرار دامنه کامل، ۷ تکرار نیمه پایین و ۷ تکرار نیمه بالا.",
    "drop_set": "تکرار تعیین‌شده را انجام دهید، وزنه را سبک کنید و تکرار تعیین‌شده را ادامه دهید.",
    "low_to_high": "Low To High: وزنه از سبک به سنگین افزایش یابد و تکرارها از زیاد به کم باشد.",
    "high_to_low": "High To Low: وزنه از سنگین به سبک کاهش یابد و تکرارها از کم به زیاد باشد.",
    "triset": "Triset: این حرکت را همراه دو حرکت بعدی، پشت سر هم و بدون وقفهٔ طولانی اجرا کنید.",
    "super_set": "Super-Set: این حرکت را همراه حرکت دوم، پشت سر هم اجرا کنید.",
    "gvt": "GVT: وزنه‌ای انتخاب کنید که تکرارهای تعیین‌شده را با فرم صحیح کامل کنید.",
    "fst_7": "FST-7: ۷ ست با ۳۰ ثانیه استراحت بین ست‌ها اجرا شود.",
    "express_circuits": "Express Circuits: حرکت بعدی را با حداقل استراحت آغاز کنید.",
    "super_slow": "حرکت را آهسته، ۵ تا ۱۰ ثانیه در فاز مثبت و ۵ تا ۱۰ ثانیه در فاز منفی اجرا کنید.",
    "negative": "بخش مثبت حرکت با یار کمکی انجام شود و بخش منفی به‌صورت کنترل‌شده ۵ ثانیه طول بکشد.",
    "rest_pause": "پس از ناتوانی، ۱۵ ثانیه استراحت کنید و دوباره تا ناتوانی اجرا کنید؛ این کار را سه بار تکرار کنید.",
}
GROUP_METHODS = {"super_set", "triset"}


def backfill_movement_prescriptions(apps, schema_editor):
    ProgramExercise = apps.get_model("account", "WorkoutProgramExercise")
    MovementPrescription = apps.get_model("account", "WorkoutProgramMovementPrescription")
    for item in ProgramExercise.objects.all().iterator():
        old_method = item.training_method or "normal"
        group_method = old_method if old_method in GROUP_METHODS else ""
        primary_method = "normal" if group_method else old_method
        instruction = METHOD_NOTES.get(group_method or primary_method, "")
        original_note = item.note or ""
        suffix = f" — {instruction}" if instruction else ""
        if suffix and original_note.endswith(suffix):
            item.note = original_note[:-len(suffix)].rstrip()
        item.training_method = primary_method
        item.group_method = group_method
        item.group_method_instruction = METHOD_NOTES.get(group_method, "")
        item.save(update_fields=["training_method", "group_method", "group_method_instruction", "note"])
        MovementPrescription.objects.create(
            program_exercise_id=item.pk,
            slot="main",
            training_method=primary_method,
            instruction_snapshot=METHOD_NOTES.get(primary_method, ""),
            target_load_kg=item.target_load_kg,
            target_load_percent_1rm=item.target_load_percent_1rm,
            target_rpe=item.target_rpe,
            target_rir=item.target_rir,
        )


class Migration(migrations.Migration):
    dependencies = [("account", "0165_revoke_coach_subscription")]

    operations = [
        migrations.AddField(
            model_name="workoutprogramexercise",
            name="group_method",
            field=models.CharField(
                blank=True,
                choices=[("super_set", "سوپرست"), ("triset", "تری‌ست")],
                default="",
                max_length=32,
                verbose_name="روش گروهی حرکت‌ها",
            ),
        ),
        migrations.AddField(
            model_name="workoutprogramexercise",
            name="group_method_instruction",
            field=models.TextField(blank=True, verbose_name="راهنمای ذخیره‌شدهٔ روش گروهی"),
        ),
        migrations.CreateModel(
            name="WorkoutProgramMovementPrescription",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("slot", models.CharField(choices=[("main", "حرکت اصلی"), ("superset", "حرکت دوم"), ("third", "حرکت سوم")], max_length=12, verbose_name="جایگاه حرکت")),
                ("training_method", models.CharField(choices=[("normal", "معمولی"), ("pyramid", "Pyramid"), ("reverse_pyramid", "Reverse Pyramid"), ("21_reps", "21 Reps"), ("drop_set", "Drop Set"), ("low_to_high", "Low To High"), ("high_to_low", "High To Low"), ("triset", "Triset"), ("super_set", "Super-Set"), ("gvt", "GVT (German Volume Training)"), ("fst_7", "FST-7"), ("express_circuits", "Express Circuits"), ("super_slow", "Super Slow Systems"), ("negative", "Negative Training"), ("rest_pause", "Rest-Pause Technique")], default="normal", max_length=32, verbose_name="روش تمرین")),
                ("instruction_snapshot", models.TextField(blank=True, verbose_name="راهنمای روش هنگام ثبت")),
                ("target_load_kg", models.DecimalField(blank=True, decimal_places=2, max_digits=8, null=True, verbose_name="بار هدف، کیلوگرم")),
                ("target_load_percent_1rm", models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True, verbose_name="درصد بار هدف از یک تکرار بیشینه")),
                ("target_rpe", models.PositiveSmallIntegerField(blank=True, null=True, validators=[django.core.validators.MinValueValidator(0), django.core.validators.MaxValueValidator(10)], verbose_name="RPE هدف")),
                ("target_rir", models.PositiveSmallIntegerField(blank=True, null=True, validators=[django.core.validators.MinValueValidator(0), django.core.validators.MaxValueValidator(10)], verbose_name="RIR هدف")),
                ("program_exercise", models.ForeignKey(on_delete=models.deletion.CASCADE, related_name="movement_prescriptions", to="account.workoutprogramexercise", verbose_name="ردیف حرکت برنامه")),
            ],
            options={
                "verbose_name": "نسخهٔ حرکت برنامه",
                "verbose_name_plural": "نسخه‌های حرکت برنامه",
                "ordering": ["slot", "pk"],
            },
        ),
        migrations.AddConstraint(
            model_name="workoutprogrammovementprescription",
            constraint=models.UniqueConstraint(fields=("program_exercise", "slot"), name="workout_movement_prescription_slot_unique"),
        ),
        migrations.AddConstraint(
            model_name="workoutprogrammovementprescription",
            constraint=models.CheckConstraint(condition=models.Q(("target_load_kg__isnull", True), ("target_load_kg__gte", Decimal("0")), _connector="OR"), name="workout_movement_prescription_load_nonnegative"),
        ),
        migrations.AddConstraint(
            model_name="workoutprogrammovementprescription",
            constraint=models.CheckConstraint(condition=models.Q(("target_load_percent_1rm__isnull", True), ("target_load_percent_1rm__lte", Decimal("150")), _connector="OR"), name="workout_movement_prescription_percent_max_150"),
        ),
        migrations.RunPython(backfill_movement_prescriptions, migrations.RunPython.noop),
    ]
