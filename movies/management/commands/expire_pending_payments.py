from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from movies.models import PaymentTransaction, Booking, SeatReservation, ShowTime
from movies.seat_services import expire_showtime_holds
from movies.payment_services import (
    PaymentGatewayError,
    capture_authorized_payment,
    get_payments_for_order,
    mark_attempt_authorized,
    mark_attempt_captured,
    mark_attempt_failed,
    release_failed_attempt_if_due,
)
from movies.views import _complete_paid_booking_artifacts


class Command(BaseCommand):
    help = "Reconcile Razorpay attempts, capture authorised payments, and release unpaid seat holds."

    def handle(self, *args, **options):
        current_time = timezone.now()
        attempts = PaymentTransaction.objects.filter(
            Q(status="created", expires_at__lte=current_time)
            | Q(status="authorized")
            | Q(status="failed", failure_release_at__lte=current_time)
        ).select_related("booking")

        checked = released = confirmed = deferred = 0
        for payment in attempts.iterator():
            checked += 1
            try:
                gateway_payments = get_payments_for_order(payment.razorpay_order_id)
                captured = next((item for item in gateway_payments if item.get("status") == "captured"), None)
                authorized = next((item for item in gateway_payments if item.get("status") == "authorized"), None)
                failed = next((item for item in gateway_payments if item.get("status") == "failed"), None)

                if captured:
                    result = mark_attempt_captured(payment, captured)
                    if result == "confirmed_now":
                        booking = Booking.objects.get(pk=payment.booking_id)
                        _complete_paid_booking_artifacts(booking, None)
                        confirmed += 1
                    continue

                if authorized:
                    if payment.status != "authorized":
                        mark_attempt_authorized(payment, authorized)
                    final_entity = capture_authorized_payment(payment, authorized)
                    if final_entity.get("status") == "captured":
                        result = mark_attempt_captured(payment, final_entity)
                        if result == "confirmed_now":
                            booking = Booking.objects.get(pk=payment.booking_id)
                            _complete_paid_booking_artifacts(booking, None)
                            confirmed += 1
                    elif final_entity.get("status") == "failed":
                        mark_attempt_failed(
                            payment,
                            status="failed",
                            error_code=final_entity.get("error_code", ""),
                            error_description=final_entity.get("error_description", ""),
                            raw_response=final_entity,
                        )
                    else:
                        mark_attempt_authorized(payment, final_entity)
                        deferred += 1
                    continue

                if failed:
                    if payment.status != "failed":
                        mark_attempt_failed(
                            payment,
                            status="failed",
                            error_code=failed.get("error_code", ""),
                            error_description=failed.get("error_description", ""),
                            raw_response=failed,
                        )
                    payment.refresh_from_db()
                    if payment.failure_release_at and payment.failure_release_at <= current_time:
                        if release_failed_attempt_if_due(payment):
                            released += 1
                    continue

                # No capture, authorization or failed payment exists at Razorpay.
                # A created order with an expired local hold can now be safely released.
                if payment.status == "created" and payment.expires_at <= current_time:
                    if mark_attempt_failed(
                        payment,
                        status="expired",
                        error_description="Payment reservation timed out; Razorpay reports no completed payment.",
                    ):
                        released += 1
                elif payment.status == "authorized" and payment.expires_at <= current_time:
                    if mark_attempt_failed(
                        payment,
                        status="expired",
                        error_description="Authorisation is no longer active at Razorpay; the seat hold expired.",
                    ):
                        released += 1
                elif payment.status == "failed" and payment.failure_release_at and payment.failure_release_at <= current_time:
                    if release_failed_attempt_if_due(payment):
                        released += 1
                else:
                    deferred += 1

            except PaymentGatewayError as exc:
                # Fail closed: retain the hold and retry reconciliation next run.
                deferred += 1
                self.stderr.write(self.style.WARNING(
                    f"Deferred {payment.razorpay_order_id}: {exc}"
                ))

        # Expire anonymous/pre-payment seat holds even when no user reloads the seat map.
        stale_showtime_ids = SeatReservation.objects.filter(
            status="reserved", reserved_until__lte=timezone.now()
        ).values_list("showtime_id", flat=True).distinct()
        expired_holds = 0
        for showtime_id in stale_showtime_ids.iterator():
            try:
                expired_holds += expire_showtime_holds(showtime_id)
            except ShowTime.DoesNotExist:
                continue

        self.stdout.write(self.style.SUCCESS(
            f"Checked {checked}; payment seats released {released}; expired seat holds released {expired_holds}; bookings confirmed {confirmed}; deferred {deferred}."
        ))
