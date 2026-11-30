from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("account", "0115_hierarchical_body_parts_and_main_volume"),
    ]

    operations = [
        migrations.AlterField(
            model_name="musclevolumelandmark",
            name="body_part",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="volume_landmarks",
                to="account.exercisebodypart",
                verbose_name="دستهٔ اصلی بدن",
            ),
        ),
    ]
