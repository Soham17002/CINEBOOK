"""Server-side Razorpay integration and idempotent booking/payment state transitions."""
import base64
import hashlib
import hmac
import json
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from .models import Booking, MovieBookingHistory, PaymentTransaction, ShowTime, SeatReservation


class PaymentGatewayError(Exception):
    """A safe, user-displayable gateway error (credentials are never included)."""


def razorpay_is_configured():
    return bool(
        getattr(settings, "RAZORPAY_KEY_ID", "")
        and getattr(settings, "RAZORPAY_KEY_SECRET", "")
    )


def amount_to_paise(amount):
    value = (Decimal(str(amount)) * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(value)


def razorpay_api_request(method, endpoint, payload=None):
    """Call Razorpay REST API with Basic Auth. Secrets stay server-side."""
    key_id = getattr(settings, "RAZORPAY_KEY_ID", "")
    key_secret = getattr(settings, "RAZORPAY_KEY_SECRET", "")
    if not key_id or not key_secret:
        raise PaymentGatewayError("Razorpay Test API keys are not configured. Add them to your environment first.")

    token = base64.b64encode(f"{key_id}:{key_secret}".encode("utf-8")).decode("ascii")
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = Request(
        f"https://api.razorpay.com/v1{endpoint}",
        data=body,
        method=method.upper(),
        headers={
            "Authorization": f"Basic {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        try:
            data = json.loads(exc.read().decode("utf-8"))
            description = data.get("error", {}).get("description") or "Razorpay rejected the request."
            code = data.get("error", {}).get("code") or "gateway_error"
        except Exception:
            description, code = "Razorpay rejected the request.", "gateway_error"
        raise PaymentGatewayError(f"{description} ({code})") from exc
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        raise PaymentGatewayError("Could not connect to Razorpay. Please try again.") from exc


def create_payment_attempt(booking):
    """Create a Razorpay order within the active twenty-minute seat hold."""
    currency = getattr(settings, "RAZORPAY_CURRENCY", "INR")
    amount = amount_to_paise(booking.total_amount)
    if amount <= 0:
        raise PaymentGatewayError("The booking total must be greater than zero.")
    hold_minutes = int(getattr(settings, "RAZORPAY_PAYMENT_HOLD_MINUTES", 15))
    expires_at = timezone.now() + timedelta(minutes=hold_minutes)
    if booking.seat_numbers:
        held = list(SeatReservation.objects.filter(
            booking=booking, status="reserved", reserved_until__isnull=False
        ).values_list("seat_label", "reserved_until"))
        held_labels = {label for label, _ in held}
        if held_labels != set(booking.seat_numbers):
            raise PaymentGatewayError("The selected seat reservation is missing or has expired. Please select seats again.")
        seat_expiry = min(expiry for _, expiry in held)
        expires_at = min(expires_at, seat_expiry)
    if expires_at <= timezone.now():
        raise PaymentGatewayError("The seat reservation has expired. Please select seats again.")

    order = razorpay_api_request("POST", "/orders", {
        "amount": amount,
        "currency": currency,
        "receipt": f"cb-{booking.booking_id.hex[:32]}",
        "notes": {"cinebook_booking_id": str(booking.booking_id)},
    })
    if not order.get("id") or int(order.get("amount", -1)) != amount or order.get("currency") != currency:
        raise PaymentGatewayError("Razorpay returned an order that does not match this booking.")
    return PaymentTransaction.objects.create(
        booking=booking,
        amount=booking.total_amount,
        currency=currency,
        razorpay_order_id=order["id"],
        raw_response=order,
        expires_at=expires_at,
    )


def verify_checkout_signature(order_id, payment_id, signature):
    secret = getattr(settings, "RAZORPAY_KEY_SECRET", "")
    if not secret or not order_id or not payment_id or not signature:
        return False
    expected = hmac.new(
        secret.encode("utf-8"),
        f"{order_id}|{payment_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, str(signature))


def verify_webhook_signature(raw_body, signature):
    secret = getattr(settings, "RAZORPAY_WEBHOOK_SECRET", "")
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, str(signature))


def safe_payment_snapshot(payment_entity):
    """Persist only transaction metadata; never store card, UPI or customer details."""
    allowed = (
        "id", "order_id", "amount", "currency", "status", "method",
        "error_code", "error_description", "created_at", "captured_at",
    )
    return {key: payment_entity[key] for key in allowed if key in payment_entity}


def release_booking_seats_locked(booking, target_status="cancelled"):
    """Caller must hold a row lock for booking. A booking can release its hold only once."""
    if booking.status == "confirmed" or booking.seats_released:
        return False
    seat_rows = SeatReservation.objects.filter(booking=booking, status="reserved")
    seat_count = seat_rows.count()
    # Task 5 seat holds already decrement available_seats when selected.
    release_count = seat_count if booking.seat_numbers else booking.total_tickets
    if release_count:
        ShowTime.objects.filter(pk=booking.showtime_id).update(
            available_seats=F("available_seats") + release_count
        )
    if booking.seat_numbers:
        seat_rows.update(status="released", owner_token="", reserved_until=None, booking=None, updated_at=timezone.now())
    booking.seats_released = True
    booking.status = target_status
    booking.save(update_fields=["seats_released", "status", "updated_at"])
    return True


def mark_attempt_failed(payment, status="failed", error_code="", error_description="", raw_response=None):
    """Mark an attempt failed/cancelled/expired and release its seat hold exactly once."""
    showtime_id = Booking.objects.values_list("showtime_id", flat=True).get(pk=payment.booking_id)
    with transaction.atomic():
        ShowTime.objects.select_for_update().get(pk=showtime_id)
        current = PaymentTransaction.objects.select_for_update().get(pk=payment.pk)
        booking = Booking.objects.select_for_update().get(pk=current.booking_id)
        if current.status == "captured" or booking.status == "confirmed":
            return False
        if current.status in {"failed", "cancelled", "expired"}:
            return False
        if raw_response is not None:
            if raw_response.get("order_id") != current.razorpay_order_id:
                raise PaymentGatewayError("Failed payment does not belong to this Razorpay order.")
            if raw_response.get("amount") is not None and int(raw_response["amount"]) != amount_to_paise(current.amount):
                raise PaymentGatewayError("Failed payment amount does not match the booking.")
            if raw_response.get("currency") and raw_response.get("currency") != current.currency:
                raise PaymentGatewayError("Failed payment currency does not match the booking.")
            if raw_response.get("id"):
                current.razorpay_payment_id = str(raw_response["id"])
            current.raw_response = safe_payment_snapshot(raw_response)
        current.status = status
        current.error_code = str(error_code or "")[:120]
        current.error_description = str(error_description or "")[:4000]
        grace_minutes = int(getattr(settings, "RAZORPAY_FAILURE_GRACE_MINUTES", 3))
        if status == "failed":
            # Razorpay documents UPI retry flows where a payment.failed event can
            # be followed by payment.captured for the same attempt. Do not free
            # seats before that retry window has elapsed.
            current.failure_release_at = timezone.now() + timedelta(minutes=grace_minutes)
        else:
            current.failure_release_at = None
        current.save(update_fields=["status", "error_code", "error_description", "raw_response", "razorpay_payment_id", "failure_release_at", "updated_at"])
        # Cancel/expiry events release immediately. Ordinary payment.failed events
        # release after the grace window, unless a newer attempt is still active.
        if status != "failed":
            another_active_attempt = PaymentTransaction.objects.filter(
                booking=booking, status="created"
            ).exclude(pk=current.pk).exists()
            if not another_active_attempt:
                release_booking_seats_locked(booking, target_status="cancelled")
        return True



def release_failed_attempt_if_due(payment):
    """Release an unpaid hold after the gateway retry grace period has elapsed."""
    showtime_id = Booking.objects.values_list("showtime_id", flat=True).get(pk=payment.booking_id)
    with transaction.atomic():
        ShowTime.objects.select_for_update().get(pk=showtime_id)
        current = PaymentTransaction.objects.select_for_update().get(pk=payment.pk)
        if current.status != "failed" or not current.failure_release_at or current.failure_release_at > timezone.now():
            return False
        booking = Booking.objects.select_for_update().get(pk=current.booking_id)
        another_active_attempt = PaymentTransaction.objects.filter(
            booking=booking, status="created"
        ).exclude(pk=current.pk).exists()
        if another_active_attempt:
            return False
        released = release_booking_seats_locked(booking, target_status="cancelled")
        current.failure_release_at = None
        current.save(update_fields=["failure_release_at", "updated_at"])
        return released



def mark_attempt_authorized(payment, payment_entity):
    """Record a Razorpay authorization without confirming the booking."""
    payment_id = str(payment_entity.get("id") or "")
    if not payment_id or payment_entity.get("order_id") != payment.razorpay_order_id:
        raise PaymentGatewayError("Authorized payment does not belong to this Razorpay order.")
    if int(payment_entity.get("amount", -1)) != amount_to_paise(payment.amount):
        raise PaymentGatewayError("Authorized payment amount does not match the booking.")
    if payment_entity.get("currency") != payment.currency or payment_entity.get("status") != "authorized":
        raise PaymentGatewayError("Razorpay has not verified this payment as authorized.")
    showtime_id = Booking.objects.values_list("showtime_id", flat=True).get(pk=payment.booking_id)
    with transaction.atomic():
        ShowTime.objects.select_for_update().get(pk=showtime_id)
        current = PaymentTransaction.objects.select_for_update().get(pk=payment.pk)
        booking = Booking.objects.select_for_update().get(pk=current.booking_id)
        if current.status == "captured" or booking.status == "confirmed":
            return False
        current.status = "authorized"
        current.razorpay_payment_id = payment_id
        current.raw_response = safe_payment_snapshot(payment_entity)
        current.failure_release_at = None
        current.save(update_fields=["status", "razorpay_payment_id", "raw_response", "failure_release_at", "updated_at"])
    return True

def mark_attempt_captured(payment, payment_entity):
    """Record a captured payment and confirm one booking at most once."""
    payment_id = str(payment_entity.get("id") or payment.razorpay_payment_id or "")
    order_id = str(payment_entity.get("order_id") or "")
    amount = payment_entity.get("amount")
    currency = str(payment_entity.get("currency") or "")
    if not payment_id or order_id != payment.razorpay_order_id:
        raise PaymentGatewayError("Captured payment does not belong to this Razorpay order.")
    if amount is None or int(amount) != amount_to_paise(payment.amount) or currency != payment.currency:
        raise PaymentGatewayError("Captured payment amount or currency does not match the booking.")
    if payment_entity.get("status") != "captured":
        raise PaymentGatewayError("Razorpay has not confirmed this payment as captured.")

    showtime_id = Booking.objects.values_list("showtime_id", flat=True).get(pk=payment.booking_id)
    with transaction.atomic():
        ShowTime.objects.select_for_update().get(pk=showtime_id)
        current = PaymentTransaction.objects.select_for_update().get(pk=payment.pk)
        booking = Booking.objects.select_for_update().get(pk=current.booking_id)
        if current.status == "captured":
            return "already_processed"
        current.razorpay_payment_id = payment_id
        current.status = "captured"
        current.captured_at = timezone.now()
        current.raw_response = safe_payment_snapshot(payment_entity)
        current.failure_release_at = None
        current.save(update_fields=["razorpay_payment_id", "status", "captured_at", "raw_response", "failure_release_at", "updated_at"])

        # A second captured attempt must be recorded, but must never make a second booking.
        if booking.paid_transaction_id:
            current.is_duplicate = booking.paid_transaction_id != current.pk
            current.requires_refund = current.is_duplicate
            current.duplicate_note = "Another payment already confirmed this booking. Review this captured payment for refund."
            current.save(update_fields=["is_duplicate", "requires_refund", "duplicate_note", "updated_at"])
            return "duplicate_payment"

        # A delayed success after a failed/cancelled/expired hold cannot claim seats that may be sold.
        if booking.status != "pending" or booking.seats_released:
            current.is_duplicate = True
            current.requires_refund = True
            current.duplicate_note = "Payment arrived after the seat reservation was released. Refund review is required."
            current.save(update_fields=["is_duplicate", "requires_refund", "duplicate_note", "updated_at"])
            return "late_payment_refund_required"

        if booking.seat_numbers:
            active_seats = list(SeatReservation.objects.select_for_update().filter(
                booking=booking, status="reserved", reserved_until__gt=timezone.now()
            ).values_list("seat_label", flat=True))
            if set(active_seats) != set(booking.seat_numbers):
                current.is_duplicate = True
                current.requires_refund = True
                current.duplicate_note = "Payment was captured after one or more seat holds expired. Refund review is required."
                current.save(update_fields=["is_duplicate", "requires_refund", "duplicate_note", "updated_at"])
                release_booking_seats_locked(booking, target_status="cancelled")
                return "late_payment_refund_required"
            SeatReservation.objects.filter(booking=booking, status="reserved").update(
                status="booked", owner_token="", reserved_until=None, updated_at=timezone.now()
            )

        booking.paid_transaction = current
        booking.status = "confirmed"
        booking.payment_reference = payment_id
        booking.save(update_fields=["paid_transaction", "status", "payment_reference", "updated_at"])

        if booking.user_id:
            history, created = MovieBookingHistory.objects.get_or_create(
                movie_id=booking.showtime.movie_id,
                user_id=booking.user_id,
                status="confirmed",
                defaults={"tickets": booking.total_tickets},
            )
            if not created and history.tickets < booking.total_tickets:
                history.tickets = booking.total_tickets
                history.save(update_fields=["tickets"])
        return "confirmed_now"


def locate_transaction_for_order(order_id):
    return PaymentTransaction.objects.select_related(
        "booking", "booking__showtime__movie", "booking__showtime__theater__city", "booking__user"
    ).filter(razorpay_order_id=order_id).first()


def get_captured_payment_for_order(order_id):
    for item in get_payments_for_order(order_id):
        if item.get("status") == "captured":
            return item
    return None


def capture_authorized_payment(payment, payment_entity):
    """Capture a server-verified authorised payment, then fetch its final status."""
    payment_id = str(payment_entity.get("id") or payment.razorpay_payment_id or "")
    if (
        not payment_id
        or payment_entity.get("order_id") != payment.razorpay_order_id
        or payment_entity.get("status") != "authorized"
        or int(payment_entity.get("amount", -1)) != amount_to_paise(payment.amount)
        or payment_entity.get("currency") != payment.currency
    ):
        raise PaymentGatewayError("Authorised payment does not match this CINEBOOK order.")

    razorpay_api_request("POST", f"/payments/{payment_id}/capture", {
        "amount": amount_to_paise(payment.amount),
        "currency": payment.currency,
    })
    refreshed = razorpay_api_request("GET", f"/payments/{payment_id}")
    if (
        refreshed.get("order_id") != payment.razorpay_order_id
        or int(refreshed.get("amount", -1)) != amount_to_paise(payment.amount)
        or refreshed.get("currency") != payment.currency
    ):
        raise PaymentGatewayError("Razorpay returned a payment that does not match this booking.")
    return refreshed


def get_payments_for_order(order_id):
    """Return the authoritative payment entities currently associated with an order."""
    data = razorpay_api_request("GET", f"/orders/{order_id}/payments")
    items = data.get("items", [])
    return items if isinstance(items, list) else []


def get_authorized_payment_for_order(order_id):
    for item in get_payments_for_order(order_id):
        if item.get("status") == "authorized":
            return item
    return None

