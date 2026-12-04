from django.db import migrations, models
import django.db.models.deletion
from datetime import timedelta
from django.utils import timezone


def backfill_existing_bookings(apps, schema_editor):
    Booking = apps.get_model("movies", "Booking")
    SeatReservation = apps.get_model("movies", "SeatReservation")
    PaymentTransaction = apps.get_model("movies", "PaymentTransaction")
    now = timezone.now()
    showtime_ids = Booking.objects.filter(status__in=["confirmed", "pending"], seats_released=False).values_list("showtime_id", flat=True).distinct()
    for showtime_id in showtime_ids.iterator():
        occupied = set(SeatReservation.objects.filter(showtime_id=showtime_id).values_list("seat_label", flat=True))
        bookings = Booking.objects.filter(showtime_id=showtime_id, status__in=["confirmed", "pending"], seats_released=False).order_by("status", "created_at")
        for booking in bookings.iterator():
            wanted = list(booking.seat_numbers or [])
            if len(wanted) != booking.total_tickets:
                wanted = []
            assigned = []
            for label in wanted:
                label = str(label).upper()
                if label not in occupied and label[:1] in "ABCDEFGHIJ" and label[1:].isdigit() and 1 <= int(label[1:]) <= 10:
                    assigned.append(label)
                    occupied.add(label)
            for row in "ABCDEFGHIJ":
                for number in range(1, 11):
                    label = f"{row}{number}"
                    if len(assigned) >= booking.total_tickets:
                        break
                    if label not in occupied:
                        assigned.append(label)
                        occupied.add(label)
                if len(assigned) >= booking.total_tickets:
                    break
            if len(assigned) != booking.total_tickets:
                # Do not create conflicting seat claims if legacy data exceeds the 100-seat layout.
                continue
            if booking.status == "confirmed":
                status, expiry = "booked", None
            else:
                attempts = list(PaymentTransaction.objects.filter(booking_id=booking.pk, status__in=["created", "authorized"]).values_list("expires_at", flat=True))
                expiry = min(attempts) if attempts else now
                expiry = min(expiry, booking.created_at + timedelta(seconds=120))
                status = "reserved"
            for label in assigned:
                SeatReservation.objects.create(
                    showtime_id=showtime_id, seat_label=label, status=status,
                    owner_token="", booking_id=booking.pk, reserved_until=expiry,
                )
            booking.seat_numbers = assigned
            booking.save(update_fields=["seat_numbers"])


class Migration(migrations.Migration):
    dependencies = [
        ("movies", "0017_cancel_legacy_unpaid_past_bookings"),
    ]

    operations = [
        migrations.CreateModel(
            name="SeatReservation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("seat_label", models.CharField(max_length=5)),
                ("status", models.CharField(choices=[("reserved", "Temporarily reserved"), ("booked", "Booked"), ("released", "Released / available")], default="reserved", max_length=10)),
                ("owner_token", models.CharField(blank=True, db_index=True, max_length=64)),
                ("reserved_until", models.DateTimeField(blank=True, db_index=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("booking", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="seat_reservations", to="movies.booking")),
                ("showtime", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="seat_reservations", to="movies.showtime")),
            ],
            options={"ordering": ["seat_label"]},
        ),
        migrations.AddConstraint(
            model_name="seatreservation",
            constraint=models.UniqueConstraint(fields=("showtime", "seat_label"), name="uniq_showtime_seat_label"),
        ),
        migrations.AddIndex(
            model_name="seatreservation",
            index=models.Index(fields=["showtime", "status"], name="seat_show_status_idx"),
        ),
        migrations.AddIndex(
            model_name="seatreservation",
            index=models.Index(fields=["showtime", "reserved_until"], name="seat_show_expiry_idx"),
        ),
        migrations.RunPython(backfill_existing_bookings, migrations.RunPython.noop),
    ]
