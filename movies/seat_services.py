"""Transactional seat-hold operations for CINEBOOK Task 5."""
from datetime import timedelta

from django.db import IntegrityError, OperationalError, transaction
from django.db.models import F
from django.utils import timezone

from .models import Booking, PaymentTransaction, SeatReservation, ShowTime

SEAT_ROWS = "ABCDEFGHIJ"
SEATS_PER_ROW = 10
HOLD_SECONDS = 20 * 60  # 20 minutes; payment checkout window is 15 minutes


def valid_seat_labels(values):
    if not isinstance(values, list) or len(values) > 10:
        return None
    cleaned = []
    for value in values:
        if not isinstance(value, str):
            return None
        label = value.strip().upper()
        if len(label) < 2 or label[0] not in SEAT_ROWS:
            return None
        try:
            number = int(label[1:])
        except ValueError:
            return None
        if not 1 <= number <= SEATS_PER_ROW or label != f"{label[0]}{number}":
            return None
        if label not in cleaned:
            cleaned.append(label)
    return sorted(cleaned, key=lambda x: (x[0], int(x[1:])))


def expire_showtime_holds(showtime_id):
    """Expire stale holds safely. The showtime row is the serialization lock."""
    now = timezone.now()
    released_count = 0
    with transaction.atomic():
        ShowTime.objects.select_for_update().get(pk=showtime_id)
        stale = list(
            SeatReservation.objects.select_for_update().filter(
                showtime_id=showtime_id,
                status="reserved",
                reserved_until__lte=now
            )
        )
        if not stale:
            return 0
        booking_ids = sorted({r.booking_id for r in stale if r.booking_id})
        # A pending booking is released as a unit, never seat-by-seat.
        for booking_id in booking_ids:
            booking = Booking.objects.select_for_update().get(pk=booking_id)
            rows = list(SeatReservation.objects.select_for_update().filter(
                booking=booking, status="reserved"
            ))
            if booking.status != "confirmed" and not booking.seats_released:
                count = len(rows)
                if count:
                    ShowTime.objects.filter(pk=showtime_id).update(available_seats=F("available_seats") + count)
                SeatReservation.objects.filter(pk__in=[r.pk for r in rows]).update(
                    status="released", owner_token="", reserved_until=None, booking=None, updated_at=now
                )
                booking.seats_released = True
                booking.status = "cancelled"
                booking.save(update_fields=["seats_released", "status", "updated_at"])
                PaymentTransaction.objects.filter(booking=booking, status__in=["created", "authorized"]).update(
                    status="expired", failure_release_at=None, updated_at=now
                )
                released_count += count
            else:
                # A paid booking is booked permanently; stale reserved rows should not be released.
                SeatReservation.objects.filter(booking=booking, status="reserved").update(
                    status="booked", reserved_until=None, updated_at=now
                )
        unlinked = [r for r in stale if not r.booking_id]
        if unlinked:
            SeatReservation.objects.filter(pk__in=[r.pk for r in unlinked]).update(
                status="released", owner_token="", reserved_until=None, updated_at=now
            )
            ShowTime.objects.filter(pk=showtime_id).update(available_seats=F("available_seats") + len(unlinked))
            released_count += len(unlinked)
    return released_count


def reserve_seats(showtime_id, owner_token, requested_labels):
    """Replace this owner's temporary seat set atomically; unique DB constraint prevents duplicates."""
    labels = valid_seat_labels(requested_labels)
    if labels is None:
        return False, "Choose between 1 and 10 valid seats (A1–J10).", None
    now = timezone.now()
    until = now + timedelta(seconds=HOLD_SECONDS)
    try:
        if not labels:
            release_owner_holds(showtime_id, owner_token)
            return True, "Your temporary seat holds have been released.", None
        expire_showtime_holds(showtime_id)
        with transaction.atomic():
            showtime = ShowTime.objects.select_for_update().get(pk=showtime_id)
            if showtime.show_date < timezone.localdate() or (
                showtime.show_date == timezone.localdate()
                and showtime.show_time <= timezone.localtime().time().replace(tzinfo=None)
            ):
                return False, "This showtime has already started.", None
            owned = list(SeatReservation.objects.select_for_update().filter(
                showtime=showtime, owner_token=owner_token, status="reserved", booking__isnull=True
            ))
            owned_labels = {r.seat_label for r in owned}
            active_other = set(SeatReservation.objects.filter(
                showtime=showtime, status__in=["reserved", "booked"]
            ).exclude(owner_token=owner_token).values_list("seat_label", flat=True))
            active_booked = set(SeatReservation.objects.filter(
                showtime=showtime, status="booked"
            ).values_list("seat_label", flat=True))
            unavailable = (active_other | active_booked) & set(labels)
            if unavailable:
                return False, "These seats are no longer available: " + ", ".join(sorted(unavailable)), None

            removed = owned_labels - set(labels)
            if removed:
                removed_ids = [r.pk for r in owned if r.seat_label in removed]
                SeatReservation.objects.filter(pk__in=removed_ids).update(status="released", owner_token="", reserved_until=None, updated_at=now)
                ShowTime.objects.filter(pk=showtime.pk).update(available_seats=F("available_seats") + len(removed))
                showtime.refresh_from_db(fields=["available_seats"])

            new_labels = set(labels) - owned_labels
            if new_labels:
                if showtime.available_seats < len(new_labels):
                    return False, "There are not enough seats available.", None
                changed = ShowTime.objects.filter(pk=showtime.pk, available_seats__gte=len(new_labels)).update(
                    available_seats=F("available_seats") - len(new_labels)
                )
                if not changed:
                    return False, "There are not enough seats available.", None
                existing_released = {
                    row.seat_label: row
                    for row in SeatReservation.objects.select_for_update().filter(
                        showtime=showtime, seat_label__in=new_labels, status="released"
                    )
                }
                for label in sorted(new_labels):
                    row = existing_released.get(label)
                    if row:
                        SeatReservation.objects.filter(pk=row.pk, status="released").update(
                            status="reserved", owner_token=owner_token, booking=None,
                            reserved_until=until, updated_at=now,
                        )
                    else:
                        SeatReservation.objects.create(
                            showtime=showtime, seat_label=label, status="reserved",
                            owner_token=owner_token, reserved_until=until,
                        )
            SeatReservation.objects.filter(
                showtime=showtime, owner_token=owner_token, status="reserved", booking__isnull=True
            ).update(reserved_until=until, updated_at=now)
            return True, "Seats held for 20 minutes.", until
    except (IntegrityError, OperationalError, ShowTime.DoesNotExist):
        return False, "Seat selection changed at the same time. Refresh availability and try again.", None


def release_owner_holds(showtime_id, owner_token):
    now = timezone.now()
    with transaction.atomic():
        showtime = ShowTime.objects.select_for_update().get(pk=showtime_id)
        rows = list(SeatReservation.objects.select_for_update().filter(
            showtime=showtime, owner_token=owner_token, status="reserved", booking__isnull=True
        ))
        if not rows:
            return 0
        SeatReservation.objects.filter(pk__in=[r.pk for r in rows]).update(
            status="released", owner_token="", reserved_until=None, updated_at=now
        )
        ShowTime.objects.filter(pk=showtime.pk).update(available_seats=F("available_seats") + len(rows))
        return len(rows)
