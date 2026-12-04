from django.db import migrations
from django.db.models import Q
from django.utils import timezone


def cancel_legacy_unpaid_past_bookings(apps, schema_editor):
    """Close pre-payment pending bookings for shows that have already passed.

    These legacy records have no Task 4 transaction and their seats were already
    released by the previous workflow. Preserve the rows for booking history;
    never mark them paid or restore seats a second time.
    """
    Booking = apps.get_model("movies", "Booking")
    today = timezone.localdate()
    local_now = timezone.localtime().time().replace(tzinfo=None)

    Booking.objects.filter(
        status="pending",
        seats_released=True,
        paid_transaction__isnull=True,
        payment_transactions__isnull=True,
    ).filter(
        Q(showtime__show_date__lt=today)
        | Q(showtime__show_date=today, showtime__show_time__lte=local_now)
    ).update(status="cancelled")


class Migration(migrations.Migration):
    dependencies = [
        ("movies", "0016_seed_upcoming_demo_showtimes"),
    ]

    operations = [
        migrations.RunPython(
            cancel_legacy_unpaid_past_bookings,
            migrations.RunPython.noop,
        ),
    ]
