import hashlib
import hmac
import json
from datetime import date, time, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import (
    Booking, City, Genre, Movie, MovieBookingHistory, PaymentTransaction,
    PaymentWebhookEvent, ShowTime, Theater,
)
from .payment_services import (
    create_payment_attempt, mark_attempt_captured, mark_attempt_failed,
    verify_checkout_signature, verify_webhook_signature, release_failed_attempt_if_due, mark_attempt_authorized,
)


class PaymentServiceTests(TestCase):
    def setUp(self):
        self.genre = Genre.objects.create(name="Payment Genre")
        self.city = City.objects.create(name="Kolhapur", state="Maharashtra")
        self.theater = Theater.objects.create(name="Payment Cinema", city=self.city)
        self.movie = Movie.objects.create(
            title="Payment Test Movie", description="Payment workflow tests", genre=self.genre,
            language="Hindi", release_date=date(2025, 1, 1), duration=120,
        )
        self.showtime = ShowTime.objects.create(
            movie=self.movie, theater=self.theater, show_date=timezone.localdate() + timedelta(days=1),
            show_time=time(18, 0), ticket_price=Decimal("150.00"), available_seats=8,
        )
        self.user = get_user_model().objects.create_user(username="payuser", password="pay-pass-123")
        self.booking = Booking.objects.create(
            user=self.user, guest_name="Pay User", guest_email="pay@example.com",
            showtime=self.showtime, total_tickets=2, total_amount=Decimal("300.00"),
            status="pending", seats_released=False,
        )
        self.payment = PaymentTransaction.objects.create(
            booking=self.booking, amount=Decimal("300.00"), currency="INR",
            razorpay_order_id="order_test_100", expires_at=timezone.now() + timedelta(minutes=10),
        )

    def captured_entity(self, payment_id="pay_test_100", order_id=None):
        return {
            "id": payment_id,
            "order_id": order_id or self.payment.razorpay_order_id,
            "amount": 30000,
            "currency": "INR",
            "status": "captured",
        }

    def test_captured_payment_confirms_booking_once_and_updates_history(self):
        result = mark_attempt_captured(self.payment, self.captured_entity())
        self.booking.refresh_from_db()
        self.assertEqual(result, "confirmed_now")
        self.assertEqual(self.booking.status, "confirmed")
        self.assertEqual(self.booking.paid_transaction_id, self.payment.pk)
        self.assertEqual(self.booking.payment_reference, "pay_test_100")
        self.assertEqual(MovieBookingHistory.objects.filter(user=self.user, movie=self.movie).count(), 1)
        self.assertEqual(mark_attempt_captured(self.payment, self.captured_entity()), "already_processed")
        self.assertEqual(Booking.objects.count(), 1)

    def test_saved_payment_snapshot_excludes_card_and_customer_data(self):
        entity = self.captured_entity()
        entity.update({"email": "private@example.com", "contact": "+911234567890", "card": {"last4": "1234"}, "vpa": "user@upi"})
        mark_attempt_captured(self.payment, entity)
        self.payment.refresh_from_db()
        self.assertIn("id", self.payment.raw_response)
        self.assertNotIn("email", self.payment.raw_response)
        self.assertNotIn("contact", self.payment.raw_response)
        self.assertNotIn("card", self.payment.raw_response)
        self.assertNotIn("vpa", self.payment.raw_response)

    def test_authorized_payment_is_recorded_but_does_not_confirm_booking(self):
        entity = {
            "id": "pay_test_authorized", "order_id": self.payment.razorpay_order_id,
            "amount": 30000, "currency": "INR", "status": "authorized",
        }
        self.assertTrue(mark_attempt_authorized(self.payment, entity))
        self.payment.refresh_from_db()
        self.booking.refresh_from_db()
        self.assertEqual(self.payment.status, "authorized")
        self.assertEqual(self.payment.razorpay_payment_id, "pay_test_authorized")
        self.assertEqual(self.booking.status, "pending")

    def test_second_captured_payment_is_recorded_but_not_a_second_booking(self):
        mark_attempt_captured(self.payment, self.captured_entity())
        second = PaymentTransaction.objects.create(
            booking=self.booking, amount=Decimal("300.00"), currency="INR",
            razorpay_order_id="order_test_101", expires_at=timezone.now() + timedelta(minutes=10),
        )
        result = mark_attempt_captured(second, self.captured_entity("pay_test_101", "order_test_101"))
        second.refresh_from_db()
        self.assertEqual(result, "duplicate_payment")
        self.assertTrue(second.is_duplicate)
        self.assertTrue(second.requires_refund)
        self.assertEqual(Booking.objects.count(), 1)

    def test_failed_payment_releases_reserved_seats_once_after_retry_grace(self):
        failed = {
            "id": "pay_test_fail", "order_id": self.payment.razorpay_order_id,
            "amount": 30000, "currency": "INR", "status": "failed",
        }
        self.assertTrue(mark_attempt_failed(self.payment, raw_response=failed))
        self.showtime.refresh_from_db()
        self.booking.refresh_from_db()
        self.payment.refresh_from_db()
        # Hold remains during the short UPI retry grace window.
        self.assertEqual(self.showtime.available_seats, 8)
        self.assertFalse(self.booking.seats_released)
        self.assertEqual(self.booking.status, "pending")
        self.assertIsNotNone(self.payment.failure_release_at)
        # The expiry command releases only after that grace window passes.
        PaymentTransaction.objects.filter(pk=self.payment.pk).update(
            failure_release_at=timezone.now() - timedelta(seconds=1)
        )
        self.payment.refresh_from_db()
        self.assertTrue(release_failed_attempt_if_due(self.payment))
        self.booking.refresh_from_db()
        self.showtime.refresh_from_db()
        self.assertTrue(self.booking.seats_released)
        self.assertEqual(self.booking.status, "cancelled")
        self.assertEqual(self.showtime.available_seats, 10)
        self.assertFalse(release_failed_attempt_if_due(self.payment))
        self.showtime.refresh_from_db()
        self.assertEqual(self.showtime.available_seats, 10)

    def test_upi_retry_can_capture_after_failed_event_during_grace(self):
        failed = {
            "id": "pay_test_upi", "order_id": self.payment.razorpay_order_id,
            "amount": 30000, "currency": "INR", "status": "failed",
        }
        mark_attempt_failed(self.payment, raw_response=failed)
        result = mark_attempt_captured(self.payment, self.captured_entity("pay_test_upi"))
        self.booking.refresh_from_db()
        self.payment.refresh_from_db()
        self.showtime.refresh_from_db()
        self.assertEqual(result, "confirmed_now")
        self.assertEqual(self.booking.status, "confirmed")
        self.assertEqual(self.payment.status, "captured")
        self.assertIsNone(self.payment.failure_release_at)
        self.assertEqual(self.showtime.available_seats, 8)

    def test_stale_failed_retry_does_not_release_new_active_attempt_seats(self):
        new_attempt = PaymentTransaction.objects.create(
            booking=self.booking, amount=Decimal("300.00"), currency="INR",
            razorpay_order_id="order_test_retry", expires_at=timezone.now() + timedelta(minutes=10),
        )
        failed = {
            "id": "pay_test_old_fail", "order_id": self.payment.razorpay_order_id,
            "amount": 30000, "currency": "INR", "status": "failed",
        }
        mark_attempt_failed(self.payment, raw_response=failed)
        self.showtime.refresh_from_db()
        self.booking.refresh_from_db()
        self.assertEqual(self.showtime.available_seats, 8)
        self.assertFalse(self.booking.seats_released)
        self.assertEqual(self.booking.status, "pending")
        self.assertEqual(new_attempt.status, "created")

    @override_settings(
        RAZORPAY_KEY_ID="rzp_test_key",
        RAZORPAY_KEY_SECRET="test_secret",
        RAZORPAY_PAYMENT_HOLD_MINUTES=15,
    )
    @patch("movies.payment_services.razorpay_api_request")
    def test_server_creates_order_with_exact_amount_and_currency(self, mock_api):
        mock_api.return_value = {"id": "order_created", "amount": 30000, "currency": "INR"}
        payment = create_payment_attempt(self.booking)
        self.assertEqual(payment.razorpay_order_id, "order_created")
        self.assertEqual(payment.amount, Decimal("300.00"))
        mock_api.assert_called_once()
        self.assertEqual(mock_api.call_args.args[0], "POST")
        self.assertEqual(mock_api.call_args.args[1], "/orders")
        self.assertEqual(mock_api.call_args.args[2]["amount"], 30000)
        remaining_seconds = (payment.expires_at - timezone.now()).total_seconds()
        self.assertGreaterEqual(remaining_seconds, 14 * 60)
        self.assertLessEqual(remaining_seconds, 15 * 60)

    @override_settings(RAZORPAY_KEY_SECRET="payment-secret", RAZORPAY_WEBHOOK_SECRET="webhook-secret")
    def test_checkout_and_webhook_signatures_are_verified(self):
        payment_sig = hmac.new(b"payment-secret", b"order_test_100|pay_1", hashlib.sha256).hexdigest()
        self.assertTrue(verify_checkout_signature("order_test_100", "pay_1", payment_sig))
        self.assertFalse(verify_checkout_signature("order_test_100", "pay_1", "bad"))
        raw = b'{"event":"payment.captured"}'
        webhook_sig = hmac.new(b"webhook-secret", raw, hashlib.sha256).hexdigest()
        self.assertTrue(verify_webhook_signature(raw, webhook_sig))
        self.assertFalse(verify_webhook_signature(raw + b" ", webhook_sig))

    @override_settings(RAZORPAY_WEBHOOK_SECRET="webhook-secret")
    @patch("movies.views.verify_webhook_signature", return_value=True)
    def test_failed_webhook_can_be_followed_by_captured_webhook_for_upi_retry(self, mock_verify):
        failed_payload = {
            "event": "payment.failed",
            "payload": {"payment": {"entity": {
                "id": "pay_upi_retry", "order_id": self.payment.razorpay_order_id,
                "amount": 30000, "currency": "INR", "status": "failed",
                "error_code": "BAD_REQUEST_ERROR", "error_description": "UPI app retry pending",
            }}},
        }
        captured_payload = {
            "event": "payment.captured",
            "payload": {"payment": {"entity": self.captured_entity("pay_upi_retry")}},
        }
        failed_response = self.client.post(
            reverse("razorpay_webhook"), json.dumps(failed_payload), content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE="test", HTTP_X_RAZORPAY_EVENT_ID="evt_upi_fail",
        )
        self.assertEqual(failed_response.status_code, 200)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, "pending")
        captured_response = self.client.post(
            reverse("razorpay_webhook"), json.dumps(captured_payload), content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE="test", HTTP_X_RAZORPAY_EVENT_ID="evt_upi_capture",
        )
        self.assertEqual(captured_response.status_code, 200)
        self.booking.refresh_from_db()
        self.payment.refresh_from_db()
        self.assertEqual(self.booking.status, "confirmed")
        self.assertEqual(self.payment.status, "captured")
        self.assertIsNone(self.payment.failure_release_at)

    @override_settings(RAZORPAY_WEBHOOK_SECRET="webhook-secret")
    @patch("movies.views.verify_webhook_signature", return_value=True)
    def test_duplicate_captured_webhook_does_not_duplicate_booking(self, mock_verify):
        payload = {
            "event": "payment.captured",
            "payload": {"payment": {"entity": self.captured_entity()}},
        }
        body = json.dumps(payload)
        headers = {"HTTP_X_RAZORPAY_SIGNATURE": "test", "HTTP_X_RAZORPAY_EVENT_ID": "evt_capture_1"}
        first = self.client.post(reverse("razorpay_webhook"), body, content_type="application/json", **headers)
        second = self.client.post(reverse("razorpay_webhook"), body, content_type="application/json", **headers)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, "confirmed")
        self.assertEqual(Booking.objects.count(), 1)
        self.assertEqual(PaymentWebhookEvent.objects.filter(event_id="evt_capture_1").count(), 1)

    @override_settings(RAZORPAY_KEY_ID="rzp_test_key", RAZORPAY_KEY_SECRET="test_secret")
    @patch("movies.views.razorpay_api_request")
    def test_checkout_callback_verifies_signature_and_server_payment_status(self, mock_api):
        entity = self.captured_entity("pay_callback_1")
        mock_api.return_value = entity
        signature = hmac.new(b"test_secret", f"{self.payment.razorpay_order_id}|pay_callback_1".encode(), hashlib.sha256).hexdigest()
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("payment_success", args=[self.booking.booking_id]),
            data=json.dumps({
                "razorpay_order_id": self.payment.razorpay_order_id,
                "razorpay_payment_id": "pay_callback_1",
                "razorpay_signature": signature,
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, "confirmed")
        self.assertEqual(self.booking.payment_reference, "pay_callback_1")

    @override_settings(RAZORPAY_KEY_ID="rzp_test_key", RAZORPAY_KEY_SECRET="test_secret")
    @patch("movies.views.capture_authorized_payment")
    @patch("movies.views.razorpay_api_request")
    def test_checkout_callback_records_authorized_payment_without_booking_confirmation(self, mock_api, mock_capture):
        authorized = {
            "id": "pay_authorized_callback", "order_id": self.payment.razorpay_order_id,
            "amount": 30000, "currency": "INR", "status": "authorized",
        }
        mock_api.return_value = authorized
        mock_capture.return_value = authorized
        signature = hmac.new(b"test_secret", f"{self.payment.razorpay_order_id}|pay_authorized_callback".encode(), hashlib.sha256).hexdigest()
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("payment_success", args=[self.booking.booking_id]),
            data=json.dumps({
                "razorpay_order_id": self.payment.razorpay_order_id,
                "razorpay_payment_id": "pay_authorized_callback",
                "razorpay_signature": signature,
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 202)
        self.booking.refresh_from_db()
        self.payment.refresh_from_db()
        self.assertEqual(self.booking.status, "pending")
        self.assertEqual(self.payment.status, "authorized")

    @patch("movies.views.get_captured_payment_for_order", return_value=None)
    def test_checkout_dismissal_keeps_seats_held_for_async_payment(self, mock_fetch):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("payment_cancelled", args=[self.booking.booking_id]),
            data=json.dumps({"payment_transaction_id": self.payment.pk}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.showtime.refresh_from_db()
        self.booking.refresh_from_db()
        self.assertEqual(self.booking.status, "pending")
        self.assertFalse(self.booking.seats_released)
        self.assertEqual(self.payment.status, "created")
        self.assertEqual(self.showtime.available_seats, 8)
        self.assertIn("Checkout closed", json.loads(response.content)["message"])


    @override_settings(RAZORPAY_KEY_ID="rzp_test_key", RAZORPAY_KEY_SECRET="test_secret")
    def test_checkout_page_uses_server_created_order_and_public_key(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("payment_checkout", args=[self.booking.booking_id, self.payment.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "https://checkout.razorpay.com/v1/checkout.js")
        self.assertContains(response, self.payment.razorpay_order_id)
        self.assertContains(response, "rzp_test_key")
        self.assertNotContains(response, "test_secret")

    @override_settings(RAZORPAY_WEBHOOK_SECRET="webhook-secret")
    @patch("movies.views.verify_webhook_signature", return_value=True)
    def test_failed_payment_webhook_releases_seats_and_stores_payment_id(self, mock_verify):
        payload = {
            "event": "payment.failed",
            "payload": {"payment": {"entity": {
                "id": "pay_webhook_failed", "order_id": self.payment.razorpay_order_id,
                "amount": 30000, "currency": "INR", "status": "failed",
                "error_code": "BAD_REQUEST_ERROR", "error_description": "Payment failed",
            }}},
        }
        response = self.client.post(
            reverse("razorpay_webhook"), json.dumps(payload), content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE="test", HTTP_X_RAZORPAY_EVENT_ID="evt_failure_1",
        )
        self.assertEqual(response.status_code, 200)
        self.booking.refresh_from_db()
        self.payment.refresh_from_db()
        self.showtime.refresh_from_db()
        self.assertEqual(self.booking.status, "pending")
        self.assertEqual(self.payment.status, "failed")
        self.assertEqual(self.payment.razorpay_payment_id, "pay_webhook_failed")
        self.assertEqual(self.showtime.available_seats, 8)
        # A later cleanup pass releases seats after the retry grace period.
        PaymentTransaction.objects.filter(pk=self.payment.pk).update(
            failure_release_at=timezone.now() - timedelta(seconds=1)
        )
        self.payment.refresh_from_db()
        self.assertTrue(release_failed_attempt_if_due(self.payment))
        self.booking.refresh_from_db()
        self.showtime.refresh_from_db()
        self.assertEqual(self.booking.status, "cancelled")
        self.assertEqual(self.showtime.available_seats, 10)

    def test_retry_does_not_create_second_order_while_authorized_attempt_is_active(self):
        self.payment.status = "authorized"
        self.payment.save(update_fields=["status"])
        self.client.force_login(self.user)
        response = self.client.get(reverse("retry_payment", args=[self.booking.booking_id]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("booking_success", args=[self.booking.booking_id]))
        self.assertEqual(self.booking.payment_transactions.count(), 1)

    @override_settings(RAZORPAY_KEY_ID="rzp_test_key", RAZORPAY_KEY_SECRET="test_secret")
    @patch("movies.views.create_payment_attempt")
    def test_retry_after_failure_reserves_seats_again(self, mock_create):
        mark_attempt_failed(self.payment, status="failed", error_description="Failed test attempt")
        def create_attempt(booking):
            return PaymentTransaction.objects.create(
                booking=booking, amount=booking.total_amount, currency="INR",
                razorpay_order_id="order_retry_new", expires_at=timezone.now() + timedelta(minutes=10),
            )
        mock_create.side_effect = create_attempt
        self.client.force_login(self.user)
        response = self.client.get(reverse("retry_payment", args=[self.booking.booking_id]))
        self.assertEqual(response.status_code, 302)
        self.assertIn("checkout", response.url)
        self.booking.refresh_from_db()
        self.showtime.refresh_from_db()
        self.assertEqual(self.booking.status, "pending")
        self.assertFalse(self.booking.seats_released)
        self.assertEqual(self.showtime.available_seats, 8)
        self.assertEqual(self.booking.payment_transactions.count(), 2)

    def test_profile_shows_booking_and_payment_history(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("profile"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "My Bookings")
        self.assertContains(response, "Payment Transactions")
        self.assertContains(response, self.payment.razorpay_order_id)

    @override_settings(RAZORPAY_WEBHOOK_SECRET="webhook-secret")
    @patch("movies.views.verify_webhook_signature", return_value=True)
    def test_payment_authorized_webhook_records_state_without_confirming_booking(self, mock_verify):
        payload = {
            "event": "payment.authorized",
            "payload": {"payment": {"entity": {
                "id": "pay_authorized_webhook",
                "order_id": self.payment.razorpay_order_id,
                "amount": 30000,
                "currency": "INR",
                "status": "authorized",
            }}},
        }
        response = self.client.post(
            reverse("razorpay_webhook"),
            json.dumps(payload),
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE="test",
            HTTP_X_RAZORPAY_EVENT_ID="evt_authorized_1",
        )
        self.assertEqual(response.status_code, 200)
        self.payment.refresh_from_db()
        self.booking.refresh_from_db()
        self.assertEqual(self.payment.status, "authorized")
        self.assertEqual(self.booking.status, "pending")

    @patch("movies.management.commands.expire_pending_payments._complete_paid_booking_artifacts")
    @patch("movies.management.commands.expire_pending_payments.capture_authorized_payment")
    @patch("movies.management.commands.expire_pending_payments.get_payments_for_order")
    def test_maintenance_command_captures_authorized_payment_and_confirms_booking(
        self, mock_get_payments, mock_capture, mock_complete
    ):
        authorized = {
            "id": "pay_late_authorized",
            "order_id": self.payment.razorpay_order_id,
            "amount": 30000,
            "currency": "INR",
            "status": "authorized",
        }
        captured = {**authorized, "status": "captured", "captured_at": int(timezone.now().timestamp())}
        mock_get_payments.return_value = [authorized]
        mock_capture.return_value = captured
        self.payment.status = "authorized"
        self.payment.razorpay_payment_id = authorized["id"]
        self.payment.save(update_fields=["status", "razorpay_payment_id", "updated_at"])

        call_command("expire_pending_payments")

        self.booking.refresh_from_db()
        self.payment.refresh_from_db()
        self.assertEqual(self.booking.status, "confirmed")
        self.assertEqual(self.payment.status, "captured")
        self.assertEqual(self.booking.paid_transaction_id, self.payment.pk)
        mock_complete.assert_called_once()

