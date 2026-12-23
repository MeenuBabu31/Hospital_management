import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("rbac", "0003_customrole"),
        ("users", "0004_change_password_otp_purpose"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="custom_role",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="users", to="rbac.customrole"),
        ),
    ]
