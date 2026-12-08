from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("account", "0134_somatotypeassessment_derived_metrics"),
    ]

    operations = [
        migrations.AddField(
            model_name="nutritionfooditem",
            name="external_source",
            field=models.CharField(blank=True, max_length=16, null=True, verbose_name="منبع بیرونی"),
        ),
        migrations.AddField(
            model_name="nutritionfooditem",
            name="external_record_id",
            field=models.CharField(blank=True, max_length=80, null=True, verbose_name="شناسه رکورد بیرونی"),
        ),
        migrations.AddField(
            model_name="nutritionfooditem",
            name="external_data_type",
            field=models.CharField(blank=True, max_length=40, verbose_name="نوع داده منبع بیرونی"),
        ),
        migrations.AddField(
            model_name="nutritionfooditem",
            name="source_imported_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="زمان دریافت از منبع"),
        ),
        migrations.AddConstraint(
            model_name="nutritionfooditem",
            constraint=models.UniqueConstraint(
                fields=("external_source", "external_record_id"),
                name="uniq_nutri_external_food",
            ),
        ),
    ]
