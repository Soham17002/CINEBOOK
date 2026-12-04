from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def mark_legacy_bookings_without_holds(apps, schema_editor):
    Booking = apps.get_model("movies", "Booking")
    # Prior Task 2 versions did not decrement available_seats for pending bookings.
    # Mark those legacy records as already released so a later failure cannot add
    # seats that were never held. Retry flow will reserve seats afresh.
    Booking.objects.exclude(status="confirmed").update(seats_released=True)


class Migration(migrations.Migration):
    dependencies = [
        ("movies", "0013_seed_movie_gallery_stills"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="booking",
            name="seats_released",
            field=models.BooleanField(default=False),
        ),
        migrations.RunPython(mark_legacy_bookings_without_holds, migrations.RunPython.noop),
        migrations.CreateModel(
            name="PaymentTransaction",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("provider", models.CharField(default="razorpay", max_length=20)),
                ("status", models.CharField(choices=[("created", "Created"), ("authorized", "Authorized"), ("captured", "Captured"), ("failed", "Failed"), ("cancelled", "Cancelled"), ("expired", "Expired")], default="created", max_length=12)),
                ("amount", models.DecimalField(decimal_places=2, max_digits=10)),
                ("currency", models.CharField(default="INR", max_length=8)),
                ("razorpay_order_id", models.CharField(max_length=80, unique=True)),
                ("razorpay_payment_id", models.CharField(blank=True, max_length=80, null=True, unique=True)),
                ("error_code", models.CharField(blank=True, max_length=120)),
                ("error_description", models.TextField(blank=True)),
                ("raw_response", models.JSONField(blank=True, default=dict)),
                ("is_duplicate", models.BooleanField(default=False, help_text="Payment captured after this booking was already paid or its seats were released.")),
                ("requires_refund", models.BooleanField(default=False, help_text="A captured payment could not be applied to a seat reservation and needs manual refund review.")),
                ("duplicate_note", models.TextField(blank=True)),
                ("expires_at", models.DateTimeField()),
                ("failure_release_at", models.DateTimeField(blank=True, help_text="Seat release time after a failed payment, allowing gateway-side retries to finish first.", null=True)),
                ("captured_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("booking", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="payment_transactions", to="movies.booking")),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.AddIndex(
            model_name="paymenttransaction",
            index=models.Index(fields=["booking", "status"], name="movies_pay_book_status_idx"),
        ),
        migrations.AddField(
            model_name="booking",
            name="paid_transaction",
            field=models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="confirmed_booking", to="movies.paymenttransaction"),
        ),
        migrations.CreateModel(
            name="PaymentWebhookEvent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("event_id", models.CharField(max_length=120, unique=True)),
                ("event_type", models.CharField(max_length=80)),
                ("payload", models.JSONField(blank=True, default=dict)),
                ("processed", models.BooleanField(default=False)),
                ("processing_error", models.TextField(blank=True)),
                ("received_at", models.DateTimeField(auto_now_add=True)),
                ("processed_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={"ordering": ["-received_at"]},
        ),
    ]
