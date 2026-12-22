from django.db import migrations, models


def backfill_booking_numbers(apps, schema_editor):
    Appointment = apps.get_model("appointments", "Appointment")
    database = schema_editor.connection.alias
    queryset = Appointment.objects.using(database).order_by(
        "doctor_id", "appointment_date", "start_time", "created_at", "id"
    ).only("id", "doctor_id", "appointment_date", "start_time")
    last_session = None
    next_number = 0
    pending = []
    for appointment in queryset.iterator(chunk_size=1000):
        session = (appointment.doctor_id, appointment.appointment_date, appointment.start_time)
        if session != last_session:
            last_session = session
            next_number = 1
        else:
            next_number += 1
        appointment.booking_number = next_number
        pending.append(appointment)
        if len(pending) >= 1000:
            Appointment.objects.using(database).bulk_update(pending, ["booking_number"], batch_size=1000)
            pending.clear()
    if pending:
        Appointment.objects.using(database).bulk_update(pending, ["booking_number"], batch_size=1000)


class Migration(migrations.Migration):
    dependencies = [("appointments", "0004_appointment_checked_in_at_and_more")]

    operations = [
        migrations.AddField(
            model_name="appointment",
            name="booking_number",
            field=models.PositiveIntegerField(null=True),
        ),
        migrations.RunPython(backfill_booking_numbers, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="appointment",
            name="booking_number",
            field=models.PositiveIntegerField(),
        ),
        migrations.AddConstraint(
            model_name="appointment",
            constraint=models.UniqueConstraint(
                fields=("doctor", "appointment_date", "start_time", "booking_number"),
                name="appointments_unique_session_booking_number",
            ),
        ),
        migrations.AlterModelOptions(
            name="appointment",
            options={"ordering": ["appointment_date", "start_time", "booking_number"]},
        ),
    ]
