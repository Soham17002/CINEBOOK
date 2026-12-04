from django.core.management.base import BaseCommand

from movies.models import Booking
from movies.views import _complete_paid_booking_artifacts


class Command(BaseCommand):
    help = "Generate any missing tickets and send the initial email for verified paid bookings."

    def handle(self, *args, **options):
        bookings = Booking.objects.filter(
            status="confirmed", paid_transaction__isnull=False
        ).filter(
            pdf_ticket=""
        ) | Booking.objects.filter(
            status="confirmed", paid_transaction__isnull=False, qr_code=""
        ) | Booking.objects.filter(
            status="confirmed", paid_transaction__isnull=False, email_status="pending", email_attempts=0
        )
        processed = 0
        for booking in bookings.distinct().select_related(
            "showtime__movie", "showtime__theater__city", "user"
        ).iterator():
            _complete_paid_booking_artifacts(booking, None)
            processed += 1
        self.stdout.write(self.style.SUCCESS(f"Finalized {processed} paid booking(s)."))
