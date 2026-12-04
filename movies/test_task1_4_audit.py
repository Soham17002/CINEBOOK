from datetime import date, time, timedelta
from decimal import Decimal

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from .forms import BookingForm
from .models import City, Genre, Movie, ShowTime, Theater


class Task1AndScheduleAuditTests(TestCase):
    def setUp(self):
        self.genre = Genre.objects.create(name="Audit Genre")
        self.city = City.objects.create(name="Kolhapur", state="Maharashtra")
        self.theater_a = Theater.objects.create(name="Audit Screen A", city=self.city)
        self.theater_b = Theater.objects.create(name="Audit Screen B", city=self.city)
        self.movie = Movie.objects.create(
            title="Upcoming Film",
            description="A future show test movie.",
            genre=self.genre,
            language="Hindi",
            release_date=date(2025, 1, 1),
            duration=120,
        )

    def test_booking_form_only_offers_future_shows_with_available_seats(self):
        today = timezone.localdate()
        current_time = timezone.localtime().time().replace(tzinfo=None)
        past_date = today - timedelta(days=1)
        tomorrow = today + timedelta(days=1)

        past_show = ShowTime.objects.create(
            movie=self.movie, theater=self.theater_a, show_date=past_date,
            show_time=time(19, 0), ticket_price=Decimal("150.00"), available_seats=100,
        )
        full_show = ShowTime.objects.create(
            movie=self.movie, theater=self.theater_a, show_date=tomorrow,
            show_time=time(14, 0), ticket_price=Decimal("150.00"), available_seats=0,
        )
        future_show = ShowTime.objects.create(
            movie=self.movie, theater=self.theater_b, show_date=tomorrow,
            show_time=time(19, 0), ticket_price=Decimal("200.00"), available_seats=50,
        )

        offered_ids = set(BookingForm(movie=self.movie).fields["showtime"].queryset.values_list("pk", flat=True))
        self.assertIn(future_show.pk, offered_ids)
        self.assertNotIn(past_show.pk, offered_ids)
        self.assertNotIn(full_show.pk, offered_ids)

    def test_home_handles_invalid_filter_values_without_server_error(self):
        response = self.client.get(
            "/",
            {
                "genre": "not-a-number",
                "city": "oops",
                "theater": "nope",
                "show_date": "not-a-date",
                "show_time": "banana",
                "release_date": "32-13-2026",
                "rating_min": "ten",
            },
        )
        self.assertEqual(response.status_code, 200)

    def test_schedule_generator_never_overlaps_slots_in_the_same_theater(self):
        Movie.objects.create(
            title="Second Film", description="Second schedule test movie.", genre=self.genre,
            language="English", release_date=date(2024, 1, 1), duration=110,
        )
        Movie.objects.create(
            title="Third Film", description="Third schedule test movie.", genre=self.genre,
            language="Hindi", release_date=date(2023, 1, 1), duration=100,
        )

        call_command("generate_showtimes")

        rows = list(ShowTime.objects.all().values_list("theater_id", "show_date", "show_time", "movie_id"))
        slots = [(theater_id, show_date, show_time) for theater_id, show_date, show_time, movie_id in rows]
        self.assertEqual(len(slots), len(set(slots)))
        today = timezone.localdate()
        local_now = timezone.localtime().time().replace(tzinfo=None)
        past_slots_today = sum(1 for slot in (time(10, 0), time(14, 30), time(19, 0)) if slot <= local_now)
        self.assertEqual(ShowTime.objects.count(), (14 * 2 * 3) - (2 * past_slots_today))
        self.assertEqual(
            set(ShowTime.objects.values_list("movie_id", flat=True)),
            set(Movie.objects.values_list("id", flat=True)),
        )


class LegacyBookingPaymentSafetyTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model
        from .models import Booking

        self.user = get_user_model().objects.create_user(
            username="legacy-reviewer", password="test-pass-123"
        )
        self.genre = Genre.objects.create(name="Legacy Genre")
        self.city = City.objects.create(name="Legacy City", state="Maharashtra")
        self.theater = Theater.objects.create(name="Legacy Theater", city=self.city)
        self.movie = Movie.objects.create(
            title="Legacy Film", description="Old unpaid booking", genre=self.genre,
            language="Hindi", release_date=date(2025, 1, 1), duration=120,
        )
        self.past_show = ShowTime.objects.create(
            movie=self.movie, theater=self.theater,
            show_date=timezone.localdate() - timedelta(days=2),
            show_time=time(19, 0), ticket_price=Decimal("150.00"), available_seats=100,
        )
        self.booking = Booking.objects.create(
            user=self.user, showtime=self.past_show, total_tickets=2,
            total_amount=Decimal("300.00"), status="pending", seats_released=True,
        )
        self.client.force_login(self.user)

    def test_past_legacy_booking_success_page_explains_expiry_and_hides_retry(self):
        from django.urls import reverse

        response = self.client.get(reverse("booking_success", args=[self.booking.booking_id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Booking Expired")
        self.assertContains(response, "This show has already started or passed")
        self.assertNotContains(response, "Retry Payment")
        self.assertNotContains(response, "Continue Payment")

    def test_retry_payment_rejects_past_legacy_booking_without_creating_attempt(self):
        from django.urls import reverse
        from .models import PaymentTransaction

        response = self.client.get(reverse("retry_payment", args=[self.booking.booking_id]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(PaymentTransaction.objects.filter(booking=self.booking).count(), 0)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, "pending")
        self.assertTrue(self.booking.seats_released)
