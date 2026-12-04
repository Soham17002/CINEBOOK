from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase, Client
from django.utils import timezone

from .analytics import build_dashboard_data
from .models import Booking, City, Genre, Movie, PaymentTransaction, ShowTime, Theater


class Task6AdminAnalyticsTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin_user = User.objects.create_user(
            username="analytics-admin", password="TestAdmin-Only-123!", is_staff=True
        )
        permission = Permission.objects.get(codename="view_business_analytics")
        self.admin_user.user_permissions.add(permission)
        self.client = Client()

        genre = Genre.objects.create(name="Analytics Genre")
        movie = Movie.objects.create(
            title="Analytics Movie", description="Test movie", genre=genre,
            language="English", release_date=timezone.localdate(), duration=120,
        )
        city = City.objects.create(name="Analytics City", state="Maharashtra")
        theater = Theater.objects.create(name="Analytics Theater", city=city)
        showtime = ShowTime.objects.create(
            movie=movie, theater=theater, show_date=timezone.localdate(),
            show_time=(timezone.localtime().time().replace(tzinfo=None)),
            ticket_price=Decimal("150.00"), available_seats=99,
        )
        self.booking = Booking.objects.create(
            user=self.admin_user, showtime=showtime, seat_numbers=["C5"],
            total_tickets=1, total_amount=Decimal("150.00"), status="confirmed",
            seats_released=False,
        )
        self.payment = PaymentTransaction.objects.create(
            booking=self.booking, status="captured", amount=Decimal("150.00"),
            currency="INR", razorpay_order_id="order_task6_test_1",
            razorpay_payment_id="pay_task6_test_1", expires_at=timezone.now() + timedelta(minutes=15),
            captured_at=timezone.now(), refund_status="processed",
            refund_amount=Decimal("25.00"), refunded_at=timezone.now(),
            refund_reference="rfnd_task6_test_1",
        )
        self.booking.paid_transaction = self.payment
        self.booking.save(update_fields=["paid_transaction"])

    def test_anonymous_user_redirected_to_admin_login(self):
        response = self.client.get("/admin/analytics/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response.url)

    def test_staff_without_permission_is_forbidden(self):
        User = get_user_model()
        staff = User.objects.create_user(username="staff-no-analytics", password="Pass-123!", is_staff=True)
        self.client.force_login(staff)
        response = self.client.get("/admin/analytics/")
        self.assertEqual(response.status_code, 403)

    def test_permitted_admin_sees_aggregated_dashboard(self):
        self.client.force_login(self.admin_user)
        response = self.client.get("/admin/analytics/", {"range": "today"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["revenue"]["selected"]["net"], Decimal("125.00"))
        self.assertEqual(response.context["booking_summary"]["confirmed"], 1)
        self.assertEqual(response.context["occupancy"][0]["capacity"], 100)
        self.assertEqual(response.context["occupancy"][0]["occupancy_pct"], 1.0)

    def test_permitted_admin_can_stream_csv(self):
        self.client.force_login(self.admin_user)
        response = self.client.get("/admin/analytics/export.csv", {"range": "today"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.streaming)
        content = b"".join(response.streaming_content).decode("utf-8")
        self.assertIn("Revenue", content)
        self.assertIn("User growth", content)
        self.assertIn("Analytics Theater", content)

    def test_occupancy_disambiguates_same_theater_name_across_cities(self):
        other_city = City.objects.create(name="Second Analytics City", state="Maharashtra")
        other_theater = Theater.objects.create(name="Analytics Theater", city=other_city)
        ShowTime.objects.create(
            movie=self.booking.showtime.movie, theater=other_theater,
            show_date=timezone.localdate(), show_time="19:00",
            ticket_price=Decimal("150.00"), available_seats=100,
        )
        data = build_dashboard_data(timezone.localdate(), timezone.localdate())
        labels = [row["label"] for row in data["occupancy"]]
        self.assertEqual(len(labels), 2)
        self.assertTrue(any("Analytics City" in label for label in labels))
        self.assertTrue(any("Second Analytics City" in label for label in labels))

    def test_pending_refund_is_not_deducted_from_net_revenue(self):
        self.payment.refund_status = "pending"
        self.payment.refund_amount = Decimal("25.00")
        self.payment.save(update_fields=["refund_status", "refund_amount"])
        data = build_dashboard_data(timezone.localdate(), timezone.localdate())
        self.assertEqual(data["revenue"]["selected"]["captured"], Decimal("150.00"))
        self.assertEqual(data["revenue"]["selected"]["refunds"], Decimal("0.00"))
        self.assertEqual(data["revenue"]["selected"]["net"], Decimal("150.00"))

    def test_invalid_custom_date_range_returns_bad_request_for_csv(self):
        self.client.force_login(self.admin_user)
        response = self.client.get("/admin/analytics/export.csv", {"range": "custom", "start": "2026-12-02", "end": "2026-12-01"})
        self.assertEqual(response.status_code, 400)
