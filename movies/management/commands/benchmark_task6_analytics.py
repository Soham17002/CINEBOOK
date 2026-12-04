"""Measure Task 6 dashboard query runtime on the current database."""
from datetime import date, timedelta
from time import perf_counter

from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from movies.analytics import build_dashboard_data
from movies.models import Booking


class Command(BaseCommand):
    help = "Benchmark aggregated CINEBOOK analytics for a date range without loading booking rows."

    def add_arguments(self, parser):
        parser.add_argument("--start", help="Start date YYYY-MM-DD; default: 30 days ago")
        parser.add_argument("--end", help="End date YYYY-MM-DD; default: today")

    def handle(self, *args, **options):
        today = timezone.localdate()
        try:
            start = date.fromisoformat(options["start"]) if options.get("start") else today - timedelta(days=29)
            end = date.fromisoformat(options["end"]) if options.get("end") else today
        except ValueError as exc:
            raise CommandError("Dates must use YYYY-MM-DD.") from exc
        if start > end:
            raise CommandError("--start must be on or before --end.")

        booking_count = Booking.objects.count()
        self.stdout.write(f"Total bookings in database: {booking_count:,}")
        self.stdout.write(f"Date range: {start.isoformat()} through {end.isoformat()}")
        started = perf_counter()
        with CaptureQueriesContext(connection) as captured:
            build_dashboard_data(start, end)
        elapsed = perf_counter() - started
        self.stdout.write(self.style.SUCCESS(f"Dashboard aggregation runtime: {elapsed:.3f} seconds"))
        self.stdout.write(self.style.SUCCESS(f"SQL queries executed: {len(captured)}"))
        self.stdout.write("Only aggregate/grouped results were evaluated; raw booking rows were not iterated.")
