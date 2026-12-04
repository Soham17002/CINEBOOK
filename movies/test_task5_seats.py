import json
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import City, Genre, Movie, ShowTime, Theater, SeatReservation, Booking, PaymentTransaction
from .seat_services import reserve_seats, expire_showtime_holds, release_owner_holds
from .payment_services import mark_attempt_captured


class SmartSeatReservationTests(TestCase):
    def setUp(self):
        genre = Genre.objects.create(name="Task5 Test")
        movie = Movie.objects.create(
            title="Task5 Test Movie", description="Test", genre=genre,
            language="English", release_date=timezone.localdate(), duration=100,
        )
        city = City.objects.create(name="Test City", state="Test State")
        theater = Theater.objects.create(name="Test Theater", city=city)
        tomorrow = timezone.localdate() + timedelta(days=1)
        self.showtime = ShowTime.objects.create(
            movie=movie, theater=theater, show_date=tomorrow,
            show_time="18:00", ticket_price=Decimal("250.00"), available_seats=100,
        )

    def test_booking_form_prevents_unload_release_race_on_submit(self):
        response = self.client.get(reverse("create_booking", kwargs={"movie_id": self.showtime.movie_id}))
        self.assertEqual(response.status_code, 200)
        page = response.content.decode("utf-8")
        self.assertIn("formSubmitting = true", page)
        self.assertIn("if (!formSubmitting && activeShowtime && selected.length)", page)
        self.assertIn("!busy && !formSubmitting", page)

    def test_hold_is_unique_between_owners(self):
        ok, _, expiry = reserve_seats(self.showtime.pk, "owner-a", ["A1", "A2"])
        self.assertTrue(ok)
        self.assertIsNotNone(expiry)
        ok, message, _ = reserve_seats(self.showtime.pk, "owner-b", ["A1"])
        self.assertFalse(ok)
        self.assertIn("A1", message)
        self.showtime.refresh_from_db()
        self.assertEqual(self.showtime.available_seats, 98)
        self.assertEqual(SeatReservation.objects.filter(showtime=self.showtime, status="reserved").count(), 2)

    def test_owner_can_modify_selection_and_release_removed_seat(self):
        self.assertTrue(reserve_seats(self.showtime.pk, "owner-a", ["B1", "B2"])[0])
        self.assertTrue(reserve_seats(self.showtime.pk, "owner-a", ["B2", "B3"])[0])
        self.showtime.refresh_from_db()
        self.assertEqual(self.showtime.available_seats, 98)
        active = set(SeatReservation.objects.filter(showtime=self.showtime, status="reserved").values_list("seat_label", flat=True))
        self.assertEqual(active, {"B2", "B3"})

    def test_two_minute_expiry_releases_unpaid_holds(self):
        self.assertTrue(reserve_seats(self.showtime.pk, "owner-a", ["C1", "C2"])[0])
        SeatReservation.objects.filter(showtime=self.showtime, owner_token="owner-a").update(
            reserved_until=timezone.now() - timedelta(seconds=1)
        )
        released = expire_showtime_holds(self.showtime.pk)
        self.assertEqual(released, 2)
        self.showtime.refresh_from_db()
        self.assertEqual(self.showtime.available_seats, 100)
        self.assertFalse(SeatReservation.objects.filter(showtime=self.showtime, status="reserved").exists())

    def test_release_owner_holds_returns_seats_once(self):
        self.assertTrue(reserve_seats(self.showtime.pk, "owner-a", ["D1"])[0])
        self.assertEqual(release_owner_holds(self.showtime.pk, "owner-a"), 1)
        self.assertEqual(release_owner_holds(self.showtime.pk, "owner-a"), 0)
        self.showtime.refresh_from_db()
        self.assertEqual(self.showtime.available_seats, 100)

    def test_booking_hold_expiry_cancels_booking_and_releases_once(self):
        self.assertTrue(reserve_seats(self.showtime.pk, "owner-a", ["E1", "E2"])[0])
        booking = Booking.objects.create(
            showtime=self.showtime, seat_numbers=["E1", "E2"], total_tickets=2,
            total_amount=Decimal("500.00"), status="pending", seats_released=False,
        )
        SeatReservation.objects.filter(showtime=self.showtime, owner_token="owner-a").update(
            booking=booking, owner_token="", reserved_until=timezone.now() - timedelta(seconds=1)
        )
        self.assertEqual(expire_showtime_holds(self.showtime.pk), 2)
        booking.refresh_from_db()
        self.showtime.refresh_from_db()
        self.assertEqual(booking.status, "cancelled")
        self.assertTrue(booking.seats_released)
        self.assertEqual(self.showtime.available_seats, 100)
        self.assertEqual(expire_showtime_holds(self.showtime.pk), 0)

    def test_successful_payment_converts_reserved_seats_to_booked(self):
        self.assertTrue(reserve_seats(self.showtime.pk, "owner-a", ["F1", "F2"])[0])
        booking = Booking.objects.create(
            showtime=self.showtime, seat_numbers=["F1", "F2"], total_tickets=2,
            total_amount=Decimal("500.00"), status="pending", seats_released=False,
        )
        SeatReservation.objects.filter(showtime=self.showtime, owner_token="owner-a").update(
            booking=booking, owner_token="", reserved_until=timezone.now() + timedelta(seconds=120)
        )
        payment = PaymentTransaction.objects.create(
            booking=booking, amount=Decimal("500.00"), currency="INR",
            razorpay_order_id="order_task5_test", expires_at=timezone.now() + timedelta(seconds=120),
        )
        result = mark_attempt_captured(payment, {
            "id": "pay_task5_test", "order_id": payment.razorpay_order_id,
            "amount": 50000, "currency": "INR", "status": "captured",
        })
        self.assertEqual(result, "confirmed_now")
        booking.refresh_from_db()
        self.assertEqual(booking.status, "confirmed")
        self.assertEqual(set(SeatReservation.objects.filter(booking=booking).values_list("seat_label", flat=True)), {"F1", "F2"})
        self.assertFalse(SeatReservation.objects.filter(booking=booking, status="reserved").exists())
        self.assertEqual(SeatReservation.objects.filter(booking=booking, status="booked").count(), 2)

    def test_live_seat_api_shows_other_users_reservation(self):
        first_client = self.client
        first_session = first_client.session
        first_session.save()
        first_token = first_session.session_key
        self.assertTrue(reserve_seats(self.showtime.pk, first_token, ["G1"])[0])
        response = first_client.get(reverse("seat_availability", args=[self.showtime.pk]))
        self.assertEqual(response.status_code, 200)
        own_seat = next(item for item in response.json()["seats"] if item["label"] == "G1")
        self.assertEqual(own_seat["status"], "reserved")
        self.assertTrue(own_seat["mine"])

        from django.test import Client
        second_client = Client()
        second_response = second_client.get(reverse("seat_availability", args=[self.showtime.pk]))
        other_seat = next(item for item in second_response.json()["seats"] if item["label"] == "G1")
        self.assertEqual(other_seat["status"], "reserved")
        self.assertFalse(other_seat["mine"])

    def test_checkout_change_seats_releases_old_hold(self):
        self.assertTrue(reserve_seats(self.showtime.pk, "owner-change", ["H1"])[0])
        booking = Booking.objects.create(
            showtime=self.showtime, seat_numbers=["H1"], total_tickets=1,
            total_amount=Decimal("250.00"), status="pending", seats_released=False,
        )
        SeatReservation.objects.filter(showtime=self.showtime, owner_token="owner-change").update(
            booking=booking, owner_token="", reserved_until=timezone.now() + timedelta(seconds=120)
        )
        PaymentTransaction.objects.create(
            booking=booking, amount=Decimal("250.00"), currency="INR",
            razorpay_order_id="order_change_seat", expires_at=timezone.now() + timedelta(seconds=120),
        )
        response = self.client.post(reverse("change_booking_seats", args=[booking.booking_id]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("create_booking", args=[self.showtime.movie_id]))
        booking.refresh_from_db()
        self.showtime.refresh_from_db()
        self.assertEqual(booking.status, "cancelled")
        self.assertTrue(booking.seats_released)
        self.assertEqual(self.showtime.available_seats, 100)

    def test_released_seat_can_be_reserved_again_without_duplicate_row(self):
        self.assertTrue(reserve_seats(self.showtime.pk, "owner-a", ["J10"])[0])
        self.assertEqual(release_owner_holds(self.showtime.pk, "owner-a"), 1)
        self.assertTrue(reserve_seats(self.showtime.pk, "owner-b", ["J10"])[0])
        self.assertEqual(SeatReservation.objects.filter(showtime=self.showtime, seat_label="J10").count(), 1)
        self.assertEqual(SeatReservation.objects.get(showtime=self.showtime, seat_label="J10").owner_token, "owner-b")

    def test_booking_page_renders_interactive_seat_map(self):
        response = self.client.get(reverse("create_booking", args=[self.showtime.movie_id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Live Seat Availability")
        self.assertContains(response, 'id="seat-grid"')
        self.assertContains(response, "Select up to 10 seats")

    def test_late_captured_payment_after_expiry_is_flagged_for_refund(self):
        self.assertTrue(reserve_seats(self.showtime.pk, "owner-late", ["I1"])[0])
        booking = Booking.objects.create(
            showtime=self.showtime, seat_numbers=["I1"], total_tickets=1,
            total_amount=Decimal("250.00"), status="pending", seats_released=False,
        )
        SeatReservation.objects.filter(showtime=self.showtime, owner_token="owner-late").update(
            booking=booking, owner_token="", reserved_until=timezone.now() - timedelta(seconds=1)
        )
        payment = PaymentTransaction.objects.create(
            booking=booking, amount=Decimal("250.00"), currency="INR",
            razorpay_order_id="order_late_task5", expires_at=timezone.now() - timedelta(seconds=1),
        )
        expire_showtime_holds(self.showtime.pk)
        result = mark_attempt_captured(payment, {
            "id": "pay_late_task5", "order_id": payment.razorpay_order_id,
            "amount": 25000, "currency": "INR", "status": "captured",
        })
        self.assertEqual(result, "late_payment_refund_required")
        payment.refresh_from_db()
        booking.refresh_from_db()
        self.assertTrue(payment.requires_refund)
        self.assertEqual(booking.status, "cancelled")
        self.assertTrue(booking.seats_released)
