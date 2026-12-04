from datetime import time, timedelta

from django.db import migrations
from django.utils import timezone


def seed_upcoming_demo_showtimes(apps, schema_editor):
    """Give the sample catalogue upcoming, non-overlapping demo showtimes."""
    Movie = apps.get_model("movies", "Movie")
    Theater = apps.get_model("movies", "Theater")
    ShowTime = apps.get_model("movies", "ShowTime")

    movies = list(Movie.objects.order_by("id").values_list("id", flat=True))
    theaters = list(Theater.objects.order_by("id").values_list("id", flat=True))
    if not movies or not theaters:
        return

    slots = ((time(10, 0), 150), (time(14, 30), 200), (time(19, 0), 250))
    start_date = timezone.localdate()

    for day_index in range(14):
        show_date = start_date + timedelta(days=day_index)
        for theater_index, theater_id in enumerate(theaters):
            for slot_index, (show_time, price) in enumerate(slots):
                # Each theatre is treated as one screen: one title per time slot.
                movie_id = movies[(theater_index + day_index + slot_index * 5) % len(movies)]
                occupied = ShowTime.objects.filter(
                    theater_id=theater_id,
                    show_date=show_date,
                    show_time=show_time,
                ).exists()
                if occupied:
                    continue
                ShowTime.objects.create(
                    movie_id=movie_id,
                    theater_id=theater_id,
                    show_date=show_date,
                    show_time=show_time,
                    ticket_price=price,
                    available_seats=100,
                )


class Migration(migrations.Migration):
    dependencies = [
        ("movies", "0015_repair_payment_failure_release_at"),
    ]

    operations = [
        migrations.RunPython(
            seed_upcoming_demo_showtimes,
            migrations.RunPython.noop,
        ),
    ]
