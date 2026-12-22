from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("doctors", "0001_initial")]

    operations = [
        migrations.AddField(
            model_name="doctorschedule",
            name="break_start_time",
            field=models.TimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="doctorschedule",
            name="break_end_time",
            field=models.TimeField(blank=True, null=True),
        ),
    ]
