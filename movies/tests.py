from django.core import mail
import json
from django.test import override_settings
from datetime import date, time, timedelta
from unittest.mock import patch
from decimal import Decimal
from django.core.files.uploadedfile import SimpleUploadedFile

from .models import Genre, Movie, City, Theater, ShowTime, Booking, MovieReview, ReviewReport, PaymentTransaction, SeatReservation
from .views import send_booking_confirmation_email, generate_pdf_ticket
from datetime import date, time, timedelta
from decimal import Decimal
import uuid

from django.test import TestCase
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from .models import (
    Genre, Movie, City, Theater, ShowTime,
    MovieView, MovieBookingHistory, Booking, MovieReview, ReviewReport, MovieImage
)
from .forms import BookingForm
from .seat_services import reserve_seats


class CinebookTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.genre = Genre.objects.create(name="Action")

        cls.city = City.objects.create(
            name="Mumbai",
            state="Maharashtra"
        )

        cls.theater = Theater.objects.create(
            name="PVR Test Cinema",
            city=cls.city
        )

        cls.other_city = City.objects.create(
            name="Pune",
            state="Maharashtra"
        )

        cls.other_theater = Theater.objects.create(
            name="Pune Test Cinema",
            city=cls.other_city
        )

        cls.movie1 = Movie.objects.create(
            title="Test Movie A",
            description="Action movie",
            genre=cls.genre,
            language="English",
            release_date=date(2024, 1, 1),
            duration=120,
            rating=Decimal("8.5"),
            popularity=100
        )

        cls.movie2 = Movie.objects.create(
            title="Test Movie B",
            description="Another action movie",
            genre=cls.genre,
            language="Hindi",
            release_date=date(2025, 1, 1),
            duration=130,
            rating=Decimal("7.5"),
            popularity=50
        )

        today = timezone.localdate() + timedelta(days=1)

        ShowTime.objects.create(
            movie=cls.movie1,
            theater=cls.theater,
            show_date=today,
            show_time=time(10, 0),
            ticket_price=Decimal("150"),
            available_seats=100
        )

        ShowTime.objects.create(
            movie=cls.movie2,
            theater=cls.theater,
            show_date=today,
            show_time=time(14, 30),
            ticket_price=Decimal("250"),
            available_seats=100
        )

        ShowTime.objects.create(
            movie=cls.movie1,
            theater=cls.other_theater,
            show_date=today,
            show_time=time(19, 0),
            ticket_price=Decimal("180"),
            available_seats=80
        )

    def test_homepage_loads(self):
        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 200)

    def test_movie_search(self):
        response = self.client.get(
            reverse("home"), {"q": "Test Movie A"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["result_count"], 1)

    def test_city_filter(self):
        response = self.client.get(
            reverse("home"), {"city": self.city.id}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["result_count"], 2)

    def test_theater_filter(self):
        response = self.client.get(
            reverse("home"), {"theater": self.theater.id}
        )
        self.assertEqual(response.context["result_count"], 2)

    def test_lowest_price_sorting(self):
        response = self.client.get(
            reverse("home"), {"sort": "price_low"}
        )
        movies = list(response.context["movies"])
        self.assertEqual(movies[0].id, self.movie1.id)

    def test_highest_price_sorting(self):
        response = self.client.get(
            reverse("home"), {"sort": "price_high"}
        )
        movies = list(response.context["movies"])
        self.assertEqual(movies[0].id, self.movie2.id)

    def test_show_date_filter(self):
        response = self.client.get(
            reverse("home"),
            {"show_date": (timezone.localdate() + timedelta(days=1)).isoformat()}
        )
        self.assertEqual(response.context["result_count"], 2)

    def test_show_time_filter(self):
        response = self.client.get(
            reverse("home"), {"show_time": "10:00"}
        )
        self.assertEqual(response.context["result_count"], 1)


    def test_home_movie_cards_link_directly_to_reviews(self):
        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'href="{reverse("movie_detail", args=[self.movie1.id])}#reviews"')
        self.assertContains(response, 'class="movie-button movie-reviews-link"')

    def test_movie_suggestions(self):
        response = self.client.get(
            reverse("movie_suggestions"), {"q": "Test"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["results"]), 2)

    def test_movie_detail_tracks_view(self):
        response = self.client.get(
            reverse("movie_detail", args=[self.movie1.id])
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            MovieView.objects.filter(movie=self.movie1).exists()
        )

    def test_pagination(self):
        for i in range(7):
            Movie.objects.create(
                title=f"Extra Movie {i}",
                description="Test movie",
                genre=self.genre,
                language="English",
                release_date=date(2024, 1, 1),
                duration=100,
                rating=Decimal("6.0"),
                popularity=i
            )

        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page_obj"].number, 1)
        self.assertTrue(response.context["page_obj"].has_next())

    def test_city_filter_excludes_other_city_movies(self):
        response = self.client.get(
            reverse("home"), {"city": self.other_city.id}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["result_count"], 1)
        self.assertEqual(
            response.context["movies"][0].id,
            self.movie1.id
        )

    def test_combined_city_and_theater_filter(self):
        response = self.client.get(reverse("home"), {
            "city": self.other_city.id,
            "theater": self.other_theater.id,
        })
        self.assertEqual(response.context["result_count"], 1)

    def test_price_low_and_high_sorting_with_selected_city(self):
        low = self.client.get(
            reverse("home"),
            {"city": self.other_city.id, "sort": "price_low"}
        )
        high = self.client.get(
            reverse("home"),
            {"city": self.other_city.id, "sort": "price_high"}
        )
        self.assertEqual(low.context["movies"][0].id, self.movie1.id)
        self.assertEqual(high.context["movies"][0].id, self.movie1.id)

    def test_booking_history_recommendations_exclude_booked_movie(self):
        comedy = Genre.objects.create(name="Comedy")

        booked_movie = Movie.objects.create(
            title="Booked Comedy",
            description="Comedy",
            genre=comedy,
            language="Hindi",
            release_date=date(2023, 1, 1),
            duration=100,
            rating=Decimal("8.0"),
            popularity=20,
        )

        suggested_movie = Movie.objects.create(
            title="Suggested Comedy",
            description="Comedy",
            genre=comedy,
            language="Hindi",
            release_date=date(2024, 1, 1),
            duration=110,
            rating=Decimal("9.0"),
            popularity=30,
        )

        session = self.client.session
        session["cinebook_test_session"] = True
        session.save()

        MovieBookingHistory.objects.create(
            movie=booked_movie,
            session_key=session.session_key
        )

        response = self.client.get(reverse("home"))
        recommended_ids = [
            movie.id for movie in response.context["recommendations"]
        ]

        self.assertIn(suggested_movie.id, recommended_ids)
        self.assertNotIn(booked_movie.id, recommended_ids)

    def test_minimum_rating_filter(self):
        response = self.client.get(
            reverse("home"), {"rating_min": "8"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["result_count"], 1)
        self.assertEqual(
            response.context["movies"][0].id,
            self.movie1.id
        )

    def test_exact_release_date_filter(self):
        response = self.client.get(
            reverse("home"), {"release_date": "2024-01-01"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["result_count"], 1)
        self.assertEqual(
            response.context["movies"][0].id,
            self.movie1.id
        )

    def test_authenticated_booking_history_personalizes_recommendations(self):
        comedy = Genre.objects.create(name="Comedy")

        booked_movie = Movie.objects.create(
            title="User Booked Comedy",
            description="Comedy",
            genre=comedy,
            language="Hindi",
            release_date=date(2023, 1, 1),
            duration=100,
            rating=Decimal("8.0"),
            popularity=20,
        )

        suggested_movie = Movie.objects.create(
            title="User Suggested Comedy",
            description="Comedy",
            genre=comedy,
            language="Hindi",
            release_date=date(2024, 1, 1),
            duration=110,
            rating=Decimal("9.0"),
            popularity=30,
        )

        user = get_user_model().objects.create_user(
            username="recommendation-user",
            password="test-password-123"
        )

        self.client.force_login(user)

        MovieBookingHistory.objects.create(
            movie=booked_movie,
            user=user,
            status="confirmed"
        )

        response = self.client.get(reverse("home"))
        recommended_ids = [
            movie.id for movie in response.context["recommendations"]
        ]

        self.assertIn(suggested_movie.id, recommended_ids)
        self.assertNotIn(booked_movie.id, recommended_ids)

    def test_cancelled_booking_is_not_used_for_personalization(self):
        comedy = Genre.objects.create(name="Comedy")

        cancelled_movie = Movie.objects.create(
            title="Cancelled Comedy",
            description="Comedy",
            genre=comedy,
            language="Hindi",
            release_date=date(2023, 1, 1),
            duration=100,
            rating=Decimal("8.0"),
            popularity=20,
        )

        suggested_movie = Movie.objects.create(
            title="Fallback Popular Movie",
            description="Popular",
            genre=self.genre,
            language="English",
            release_date=date(2024, 1, 1),
            duration=110,
            rating=Decimal("9.0"),
            popularity=500,
        )

        user = get_user_model().objects.create_user(
            username="cancelled-user",
            password="test-password-123"
        )

        self.client.force_login(user)

        MovieBookingHistory.objects.create(
            movie=cancelled_movie,
            user=user,
            status="cancelled"
        )

        response = self.client.get(reverse("home"))
        recommended_ids = [
            movie.id for movie in response.context["recommendations"]
        ]

        self.assertNotIn(cancelled_movie.id, recommended_ids)
        self.assertIn(suggested_movie.id, recommended_ids)

    def test_homepage_query_count_does_not_grow_with_movie_count(self):
        def capture_home_queries():
            with CaptureQueriesContext(connection) as queries:
                self.client.get(reverse("home"))
            return len(queries)

        baseline = capture_home_queries()

        for index in range(8):
            Movie.objects.create(
                title=f"ORM Scale Movie {index}",
                description="Query optimization test",
                genre=self.genre,
                language="English",
                release_date=date(2024, 1, 1),
                duration=100,
                rating=Decimal("7.0"),
                popularity=index,
            )

        expanded = capture_home_queries()

        self.assertEqual(
            baseline,
            expanded,
            "Homepage query count increased with movie rows; check for N+1 queries."
        )


class BookingValidationTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.genre = Genre.objects.create(name="Booking Action")

        cls.city = City.objects.create(
            name="Test Mumbai",
            state="Maharashtra"
        )

        cls.theater = Theater.objects.create(
            name="CINEBOOK Test Theater",
            city=cls.city
        )

        cls.movie = Movie.objects.create(
            title="Booking Test Movie",
            description="Testing booking validation",
            genre=cls.genre,
            language="English",
            release_date=date(2025, 1, 1),
            duration=120,
            rating=Decimal("8.0")
        )

        cls.other_movie = Movie.objects.create(
            title="Another Test Movie",
            description="Another movie",
            genre=cls.genre,
            language="Hindi",
            release_date=date(2025, 2, 1),
            duration=110,
            rating=Decimal("7.5")
        )

        cls.showtime = ShowTime.objects.create(
            movie=cls.movie,
            theater=cls.theater,
            show_date=timezone.localdate() + timedelta(days=1),
            show_time=time(18, 0),
            ticket_price=Decimal("150.00"),
            available_seats=10
        )

        cls.other_showtime = ShowTime.objects.create(
            movie=cls.other_movie,
            theater=cls.theater,
            show_date=timezone.localdate() + timedelta(days=1),
            show_time=time(20, 0),
            ticket_price=Decimal("200.00"),
            available_seats=10
        )

    def valid_form_data(self, **overrides):
        data = {
            "showtime": self.showtime.id,
            "guest_name": "Test Customer",
            "guest_email": "customer@example.com",
            "total_tickets": 2,
            "selected_seats": json.dumps(["A1", "A2"]),
        }
        data.update(overrides)
        return data

    def test_booking_ids_are_unique(self):
        booking1 = Booking.objects.create(showtime=self.showtime)
        booking2 = Booking.objects.create(showtime=self.showtime)

        self.assertIsInstance(booking1.booking_id, uuid.UUID)
        self.assertNotEqual(
            booking1.booking_id,
            booking2.booking_id
        )

    def test_booking_id_is_not_editable(self):
        field = Booking._meta.get_field("booking_id")
        self.assertFalse(field.editable)

    def test_valid_booking_form(self):
        form = BookingForm(
            data=self.valid_form_data(),
            movie=self.movie
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_invalid_email_is_rejected(self):
        form = BookingForm(
            data=self.valid_form_data(
                guest_email="invalid-email"
            ),
            movie=self.movie
        )
        self.assertFalse(form.is_valid())
        self.assertIn("guest_email", form.errors)

    def test_ticket_quantity_limits(self):
        for quantity in [0, 11]:
            with self.subTest(quantity=quantity):
                form = BookingForm(
                    data=self.valid_form_data(
                        total_tickets=quantity
                    ),
                    movie=self.movie
                )
                self.assertFalse(form.is_valid())
                self.assertIn("total_tickets", form.errors)

    def test_showtime_from_another_movie_is_rejected(self):
        form = BookingForm(
            data=self.valid_form_data(
                showtime=self.other_showtime.id
            ),
            movie=self.movie
        )
        self.assertFalse(form.is_valid())
        self.assertIn("showtime", form.errors)

    @override_settings(RAZORPAY_KEY_ID="rzp_test_key", RAZORPAY_KEY_SECRET="test_secret")
    @patch("movies.views.create_payment_attempt")
    def test_booking_is_created_with_correct_amount_and_seats_are_reserved(self, mock_create_payment):
        def create_attempt(booking):
            return PaymentTransaction.objects.create(
                booking=booking, amount=booking.total_amount, currency="INR",
                razorpay_order_id="order_test_booking", expires_at=timezone.now() + timedelta(minutes=10),
            )
        mock_create_payment.side_effect = create_attempt
        session = self.client.session
        session.save()
        held, message, _ = reserve_seats(self.showtime.pk, session.session_key, ["A1", "A2"])
        self.assertTrue(held, message)
        response = self.client.post(
            reverse("create_booking", args=[self.movie.id]),
            self.valid_form_data()
        )

        self.assertEqual(response.status_code, 302)
        booking = Booking.objects.get(guest_email="customer@example.com")
        self.assertEqual(booking.total_tickets, 2)
        self.assertEqual(booking.total_amount, Decimal("300.00"))
        self.assertEqual(booking.status, "pending")
        self.assertFalse(booking.seats_released)
        active_hold = SeatReservation.objects.filter(booking=booking, status="reserved").first()
        self.assertIsNotNone(active_hold)
        hold_seconds_remaining = (active_hold.reserved_until - timezone.now()).total_seconds()
        self.assertGreaterEqual(hold_seconds_remaining, 19 * 60)
        self.showtime.refresh_from_db()
        self.assertEqual(self.showtime.available_seats, 8)
        self.assertEqual(PaymentTransaction.objects.filter(booking=booking).count(), 1)

    @override_settings(RAZORPAY_KEY_ID="rzp_test_key", RAZORPAY_KEY_SECRET="test_secret")
    def test_booking_rejects_more_tickets_than_available(self):
        self.showtime.available_seats = 1
        self.showtime.save()

        response = self.client.post(
            reverse("create_booking", args=[self.movie.id]),
            self.valid_form_data(total_tickets=2)
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Booking.objects.count(), 0)
        self.assertIn(
            "selected_seats",
            response.context["form"].errors
        )


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    STORAGES={
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
        },
        "staticfiles": {
            "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
        },
    },
)
class BookingEmailTests(TestCase):

    def setUp(self):
        mail.outbox = []

        self.genre = Genre.objects.create(name="Action")

        self.city = City.objects.create(
            name="Kolhapur",
            state="Maharashtra"
        )

        self.theater = Theater.objects.create(
            name="CINEBOOK Cinema",
            city=self.city
        )

        self.movie = Movie.objects.create(
            title="Test Movie",
            description="Email testing movie",
            genre=self.genre,
            language="English",
            release_date=date(2025, 1, 1),
            duration=120,
            rating=Decimal("8.5")
        )

        self.showtime = ShowTime.objects.create(
            movie=self.movie,
            theater=self.theater,
            show_date=date(2027, 1, 10),
            show_time=time(18, 30),
            ticket_price=Decimal("200.00"),
            available_seats=100
        )

    def test_booking_confirmation_email_is_sent(self):
        booking = Booking.objects.create(
            guest_name="Test Customer",
            guest_email="customer@example.com",
            showtime=self.showtime,
            total_tickets=2,
            total_amount=Decimal("400.00"),
            status="pending"
        )

        result = send_booking_confirmation_email(booking)

        booking.refresh_from_db()

        self.assertTrue(result)
        self.assertEqual(booking.email_status, "sent")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(str(booking.booking_id), mail.outbox[0].subject)
        self.assertIn("Test Movie", mail.outbox[0].body)

    def test_email_failure_when_recipient_is_missing(self):
        booking = Booking.objects.create(
            guest_name="Test Customer",
            guest_email="",
            showtime=self.showtime,
            total_tickets=1,
            total_amount=Decimal("200.00"),
            status="pending"
        )

        result = send_booking_confirmation_email(booking)

        booking.refresh_from_db()

        self.assertFalse(result)
        self.assertEqual(booking.email_status, "failed")
        self.assertEqual(len(mail.outbox), 0)

    def test_confirmation_email_includes_qr_attachment(self):
        booking = Booking.objects.create(
            guest_name="Test Customer",
            guest_email="customer@example.com",
            showtime=self.showtime,
            total_tickets=1,
            total_amount=Decimal("200.00"),
            status="pending",
            qr_code=SimpleUploadedFile(
                "test_qr.png",
                b"test-qr-image",
                content_type="image/png"
            )
        )

        result = send_booking_confirmation_email(booking)

        self.assertTrue(result)
        self.assertEqual(len(mail.outbox), 1)
        self.assertTrue(
            any(
                attachment[0].endswith(".png")
                for attachment in mail.outbox[0].attachments
            )
        )


@override_settings(
    STORAGES={
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
        },
        "staticfiles": {
            "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
        },
    },
)
class BookingPdfTicketTests(TestCase):
    def test_pdf_ticket_is_generated_and_saved(self):
        genre = Genre.objects.create(name="PDF Genre")
        city = City.objects.create(name="PDF City", state="Maharashtra")
        theater = Theater.objects.create(name="PDF Cinema", city=city)
        movie = Movie.objects.create(title="PDF Test Movie", description="PDF test", genre=genre, language="English", release_date=date(2025, 1, 1), duration=120, rating=Decimal("8.0"))
        showtime = ShowTime.objects.create(movie=movie, theater=theater, show_date=date(2027, 1, 10), show_time=time(18, 30), ticket_price=Decimal("200.00"), available_seats=50)
        booking = Booking.objects.create(guest_name="PDF Customer", guest_email="pdf@example.com", showtime=showtime, total_tickets=2, total_amount=Decimal("400.00"))
        generate_pdf_ticket(booking)
        booking.refresh_from_db()
        self.assertTrue(booking.pdf_ticket)
        with booking.pdf_ticket.open("rb") as ticket:
            self.assertTrue(ticket.read(4).startswith(b"%PDF"))
        booking.pdf_ticket.delete(save=True)


class Task3MovieManagementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.genre = Genre.objects.create(name="Task 3 Genre")
        cls.city = City.objects.create(name="Task 3 City", state="Maharashtra")
        cls.theater = Theater.objects.create(name="Task 3 Theatre", city=cls.city)
        cls.movie = Movie.objects.create(
            title="Task 3 Movie", description="A test movie for reviews.", genre=cls.genre,
            language="Hindi", release_date=date(2024, 1, 1), duration=120,
        )
        cls.user = get_user_model().objects.create_user(username="reviewer", password="test-pass-123")
        cls.other_user = get_user_model().objects.create_user(username="reporter", password="test-pass-123")
        past_day = timezone.localdate() - timedelta(days=2)
        cls.showtime = ShowTime.objects.create(
            movie=cls.movie, theater=cls.theater, show_date=past_day, show_time=time(12, 0),
            ticket_price=Decimal("180.00"), available_seats=90,
        )

    def make_booking(self, *, attended=True, status="confirmed"):
        return Booking.objects.create(
            user=self.user, guest_name="Reviewer", guest_email="reviewer@example.com",
            showtime=self.showtime, total_tickets=1, total_amount=Decimal("180.00"),
            status=status, attended=attended,
            attended_at=timezone.now() if attended else None,
        )

    def test_user_cannot_review_without_verified_attendance(self):
        self.make_booking(attended=False)
        self.client.login(username="reviewer", password="test-pass-123")
        response = self.client.post(reverse("movie_detail", args=[self.movie.id]), {
            "rating": 9, "title": "Good", "body": "This was a good movie overall.",
        })
        self.assertEqual(response.status_code, 302)
        self.assertFalse(MovieReview.objects.filter(movie=self.movie).exists())

    def test_verified_booking_can_submit_review_and_rating_updates(self):
        self.make_booking(attended=True)
        self.client.login(username="reviewer", password="test-pass-123")
        response = self.client.post(reverse("movie_detail", args=[self.movie.id]), {
            "rating": 9, "title": "Great film", "body": "I enjoyed this movie very much.",
        })
        self.assertEqual(response.status_code, 302)
        review = MovieReview.objects.get(movie=self.movie, user=self.user)
        self.assertTrue(review.verified_viewer)
        self.movie.refresh_from_db()
        self.assertEqual(self.movie.rating, Decimal("9.0"))

    def test_review_can_be_edited_by_owner(self):
        booking = self.make_booking(attended=True)
        review = MovieReview.objects.create(
            movie=self.movie, user=self.user, booking=booking, rating=7,
            title="Original", body="Original review body is long enough.",
        )
        self.client.login(username="reviewer", password="test-pass-123")
        response = self.client.post(reverse("edit_review", args=[review.id]), {
            "rating": 8, "title": "Updated", "body": "Updated review body is long enough.",
        })
        self.assertEqual(response.status_code, 302)
        review.refresh_from_db()
        self.assertEqual(review.rating, 8)
        self.movie.refresh_from_db()
        self.assertEqual(self.movie.rating, Decimal("8.0"))

    def test_user_can_report_another_users_review_once(self):
        booking = self.make_booking(attended=True)
        review = MovieReview.objects.create(
            movie=self.movie, user=self.user, booking=booking, rating=7,
            title="Review", body="A review that another user can report.",
        )
        self.client.login(username="reporter", password="test-pass-123")
        response = self.client.post(reverse("report_review", args=[review.id]), {"reason": "spam"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(ReviewReport.objects.filter(review=review).count(), 1)

    def test_movie_detail_has_trailer_gallery_and_review_form_sections(self):
        self.client.login(username="reviewer", password="test-pass-123")
        response = self.client.get(reverse("movie_detail", args=[self.movie.id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Official Trailer")
        self.assertContains(response, "Movie Gallery")
        self.assertContains(response, 'href="#reviews"')
        self.assertContains(response, "Book Tickets")
        self.assertContains(response, "The review form will appear here automatically")
        self.assertNotContains(response, "fieldset disabled")
        self.assertNotContains(response, "Submit Review")


    def test_review_navigation_is_clickable_from_movie_top_section(self):
        response = self.client.get(reverse("movie_detail", args=[self.movie.id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'href="#reviews"')
        self.assertContains(response, 'id="reviews"')
        self.assertContains(response, 'aria-label="Jump to viewer reviews"')

    def test_review_controls_do_not_redirect_staff_to_admin(self):
        booking = self.make_booking(attended=False, status="pending")
        staff_user = get_user_model().objects.create_superuser(
            username="reviewstaff", email="reviewstaff@example.com", password="staff-pass-123"
        )
        booking.user = staff_user
        booking.save(update_fields=["user"])
        self.client.force_login(staff_user)
        response = self.client.get(reverse("movie_detail", args=[self.movie.id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'href="#reviews"')
        self.assertNotContains(response, 'Confirm booking in Admin')
        self.assertNotContains(response, 'href="/admin/movies/booking/"')

    def test_movie_detail_uses_poster_as_gallery_fallback(self):
        self.movie.poster = "https://example.com/poster.jpg"
        self.movie.save(update_fields=["poster"])
        response = self.client.get(reverse("movie_detail", args=[self.movie.id]))
        self.assertContains(response, "https://example.com/poster.jpg")
        self.assertContains(response, "Movie Gallery")

    def test_movie_detail_embeds_saved_youtube_trailer(self):
        self.movie.trailer_url = "https://www.youtube.com/watch?v=TcMBFSGVi1c"
        self.movie.save(update_fields=["trailer_url"])
        response = self.client.get(reverse("movie_detail", args=[self.movie.id]))
        self.assertContains(response, "youtube-nocookie.com/embed/TcMBFSGVi1c")

    def test_movie_gallery_can_render_direct_image_urls(self):
        MovieImage.objects.create(
            movie=self.movie,
            image_url="https://example.com/movie-still-1.jpg",
            caption="Movie still",
        )
        response = self.client.get(reverse("movie_detail", args=[self.movie.id]))
        self.assertContains(response, "https://example.com/movie-still-1.jpg")

    def test_review_form_unlocks_after_verified_attendance(self):
        self.make_booking(attended=True)
        self.client.login(username="reviewer", password="test-pass-123")
        response = self.client.get(reverse("movie_detail", args=[self.movie.id]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "fieldset disabled")
        self.assertContains(response, "Submit Review")


    def test_eligible_user_sees_clickable_review_form(self):
        self.make_booking(attended=True)
        self.client.login(username="reviewer", password="test-pass-123")
        response = self.client.get(reverse("movie_detail", args=[self.movie.id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="review-form"')
        self.assertContains(response, 'type="submit"')
        self.assertContains(response, "Submit Review")

    def test_known_movie_gets_default_trailer_when_database_field_is_blank(self):
        movie = Movie.objects.create(
            title="3 Idiots", description="Trailer fallback test.", genre=self.genre,
            language="Hindi", release_date=date(2009, 12, 25), duration=170,
        )
        response = self.client.get(reverse("movie_detail", args=[movie.id]))
        self.assertContains(response, "youtube-nocookie.com/embed/xvszmNXdM4w")
        self.assertContains(response, "Watch trailer on YouTube")

    def test_pending_booking_explains_review_lock(self):
        self.make_booking(attended=False, status="pending")
        self.client.login(username="reviewer", password="test-pass-123")
        response = self.client.get(reverse("movie_detail", args=[self.movie.id]))
        self.assertContains(response, "Your booking is awaiting confirmation")
        self.assertContains(response, 'href="#reviews"')
        self.assertNotContains(response, "fieldset disabled")
        self.assertNotContains(response, "Submit Review")

    def test_admin_cannot_manually_confirm_unpaid_booking(self):
        booking = self.make_booking(attended=False, status="pending")
        from .admin import BookingAdmin
        self.assertIn("status", BookingAdmin.readonly_fields)
        self.assertNotIn("confirm_booking_requests", [getattr(action, "__name__", str(action)) for action in BookingAdmin.actions])
        booking.refresh_from_db()
        self.assertEqual(booking.status, "pending")

    def test_admin_can_verify_attendance_for_completed_booking(self):
        booking = self.make_booking(attended=False, status="confirmed")
        admin_user = get_user_model().objects.create_superuser(
            username="attendanceadmin", email="attendance@example.com", password="admin-pass-123"
        )
        self.client.force_login(admin_user)
        response = self.client.post(reverse("admin:movies_booking_changelist"), {
            "action": "mark_attendance_verified",
            "_selected_action": [str(booking.pk)],
            "index": "0",
        })
        booking.refresh_from_db()
        self.assertTrue(booking.attended)
        self.assertIn(response.status_code, (200, 302))

    def test_review_stays_locked_while_movie_is_still_running(self):
        local_now = timezone.localtime(timezone.now())
        scheduled_start = local_now - timedelta(minutes=15)
        running_showtime = ShowTime.objects.create(
            movie=self.movie,
            theater=self.theater,
            show_date=scheduled_start.date(),
            show_time=scheduled_start.time().replace(second=0, microsecond=0),
            ticket_price=Decimal("180.00"),
            available_seats=90,
        )
        booking = Booking.objects.create(
            user=self.user,
            guest_name="Reviewer",
            guest_email="reviewer@example.com",
            showtime=running_showtime,
            total_tickets=1,
            total_amount=Decimal("180.00"),
            status="confirmed",
            attended=True,
            attended_at=timezone.now(),
        )
        self.assertFalse(running_showtime.has_finished)
        review = MovieReview(
            movie=self.movie, user=self.user, booking=booking, rating=8,
            body="A review for a movie that is still running.",
        )
        self.assertFalse(review.verified_viewer)
        self.client.login(username="reviewer", password="test-pass-123")
        response = self.client.get(reverse("movie_detail", args=[self.movie.id]))
        self.assertContains(response, "Your booking is confirmed")
        self.assertContains(response, "The review form will appear here automatically")
        self.assertNotContains(response, "fieldset disabled")

    def test_admin_cannot_verify_attendance_before_movie_ends(self):
        local_now = timezone.localtime(timezone.now())
        scheduled_start = local_now - timedelta(minutes=15)
        running_showtime = ShowTime.objects.create(
            movie=self.movie,
            theater=self.theater,
            show_date=scheduled_start.date(),
            show_time=scheduled_start.time().replace(second=0, microsecond=0),
            ticket_price=Decimal("180.00"),
            available_seats=90,
        )
        booking = Booking.objects.create(
            user=self.user,
            guest_name="Reviewer",
            guest_email="reviewer@example.com",
            showtime=running_showtime,
            total_tickets=1,
            total_amount=Decimal("180.00"),
            status="confirmed",
            attended=False,
        )
        admin_user = get_user_model().objects.create_superuser(
            username="runningadmin", email="running@example.com", password="admin-pass-123"
        )
        self.client.force_login(admin_user)
        response = self.client.post(reverse("admin:movies_booking_changelist"), {
            "action": "mark_attendance_verified",
            "_selected_action": [str(booking.pk)],
            "index": "0",
        })
        booking.refresh_from_db()
        self.assertFalse(booking.attended)
        self.assertIn(response.status_code, (200, 302))

    def test_only_safe_youtube_links_are_embedded(self):
        from .views import _safe_youtube_embed
        self.assertEqual(
            _safe_youtube_embed("https://youtu.be/abcdefghijk"),
            "https://www.youtube-nocookie.com/embed/abcdefghijk?rel=0",
        )
        self.assertEqual(_safe_youtube_embed("https://youtube.com.evil.test/watch?v=abcdefghijk"), "")
