from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("patients", "0002_oppayment"),
    ]

    operations = [
        migrations.AddField(
            model_name="oppayment",
            name="payment_reference",
            field=models.CharField(blank=True, max_length=80),
        ),
    ]
