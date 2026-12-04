from datetime import time, timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from movies.models import Movie, Theater, ShowTime


class Command(BaseCommand):
    help = "Generate a realistic 14-day demo schedule without overlapping shows in one theatre."

    def handle(self, *args, **options):
        movies = list(Movie.objects.order_by("id"))
        theaters = list(Theater.objects.select_related("city").order_by("id"))

        if not movies:
            self.stdout.write(self.style.ERROR("No movies found!"))
            return
        if not theaters:
            self.stdout.write(self.style.ERROR("No theatres found!"))
            return

        show_slots = [
            (time(10, 0), 150),
            (time(14, 30), 200),
            (time(19, 0), 250),
        ]

        start_date = timezone.localdate()
        local_now = timezone.localtime().time().replace(tzinfo=None)
        days = 14
        created_count = skipped_count = 0

        for day_index in range(days):
            show_date = start_date + timedelta(days=day_index)
            for theater_index, theater in enumerate(theaters):
                for slot_index, (show_time, price) in enumerate(show_slots):
                    # A theatre is treated as one screen. Allocate one different
                    # movie to each slot so two movies never overlap there.
                    movie_index = (
                        theater_index + day_index + (slot_index * 5)
                    ) % len(movies)
                    movie = movies[movie_index]

                    # Do not create a demo show earlier today that has already started.
                    if show_date == start_date and show_time <= local_now:
                        skipped_count += 1
                        continue

                    occupied = ShowTime.objects.filter(
                        theater=theater,
                        show_date=show_date,
                        show_time=show_time,
                    ).exists()
                    if occupied:
                        skipped_count += 1
                        continue

                    ShowTime.objects.create(
                        movie=movie,
                        theater=theater,
                        show_date=show_date,
                        show_time=show_time,
                        ticket_price=price,
                        available_seats=100,
                    )
                    created_count += 1

        self.stdout.write(self.style.SUCCESS(
            f"Created {created_count} upcoming showtimes across {days} days."
        ))
        self.stdout.write(
            f"Occupied slots skipped: {skipped_count}. No overlapping shows were added."
        )
