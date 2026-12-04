from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("movies", "0006_booking_qr_code")]
    operations = [
        migrations.AddField(model_name="booking", name="email_attempts", field=models.PositiveSmallIntegerField(default=0)),
        migrations.AddField(model_name="booking", name="last_email_error", field=models.TextField(blank=True)),
        migrations.AddField(model_name="booking", name="last_email_attempt", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="booking", name="email_sent_at", field=models.DateTimeField(blank=True, null=True)),
    ]
