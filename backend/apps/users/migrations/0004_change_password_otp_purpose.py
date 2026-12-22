from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("users", "0003_user_deleted_at_user_is_deleted")]

    operations = [
        migrations.AlterField(
            model_name="emailotp",
            name="purpose",
            field=models.CharField(
                choices=[
                    ("VERIFY_EMAIL", "Verify Email"),
                    ("PASSWORD_RESET", "Password Reset"),
                    ("CHANGE_PASSWORD", "Change Password"),
                ],
                default="VERIFY_EMAIL",
                max_length=24,
            ),
        ),
    ]
