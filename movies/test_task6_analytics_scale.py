"""Opt-in 100k booking aggregation test.

Run with CINEBOOK_RUN_100K_ANALYTICS=1 python manage.py test movies.test_task6_analytics_scale.
It bulk-loads synthetic rows inside Django's test database and rolls them back.
"""
import os
from datetime import timedelta
from decimal import Decimal
from time import perf_counter

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from .analytics import build_dashboard_data
from .models import Booking, City, Genre, Movie, ShowTime, Theater


class Task6Analytics100kScaleTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        genre = Genre.objects.create(name="Scale Test Genre")
        movie = Movie.objects.create(
            title="Scale Test Movie", description="Synthetic benchmark",
            genre=genre, language="English", release_date=timezone.localdate(),
            duration=120,
        )
        city = City.objects.create(name="Scale Test City", state="Maharashtra")
        theater = Theater.objects.create(name="Scale Test Theater", city=city)
        cls.showtime = ShowTime.objects.create(
            movie=movie, theater=theater, show_date=timezone.localdate(),
            show_time="12:00", ticket_price=Decimal("150.00"),
            available_seats=100,
        )

    def test_aggregates_100000_bookings_without_loading_rows(self):
        if os.environ.get("CINEBOOK_RUN_100K_ANALYTICS") != "1":
            self.skipTest("Set CINEBOOK_RUN_100K_ANALYTICS=1 to run the 100k benchmark.")

        now = timezone.now()
        records = (
            Booking(
                showtime=self.showtime, status="confirmed", total_tickets=1,
                total_amount=Decimal("150.00"), seats_released=False,
                created_at=now, updated_at=now,
            )
            for _ in range(100_000)
        )
        started = perf_counter()
        Booking.objects.bulk_create(records, batch_size=2_000)
        insert_seconds = perf_counter() - started

        with CaptureQueriesContext(connection) as captured:
            started = perf_counter()
            result = build_dashboard_data(timezone.localdate(), timezone.localdate())
            query_seconds = perf_counter() - started

        self.assertEqual(result["booking_summary"]["total"], 100_000)
        self.assertEqual(result["booking_summary"]["confirmed"], 100_000)
        self.assertLessEqual(len(captured), 30)
        self._benchmark = {
            "insert_seconds": round(insert_seconds, 3),
            "aggregation_seconds": round(query_seconds, 3),
            "analytics_queries": len(captured),
        }
        print("TASK6_100K_BENCHMARK", self._benchmark)
