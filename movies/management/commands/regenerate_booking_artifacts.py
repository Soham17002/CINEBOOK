from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from movies.models import Booking
from movies.views import generate_booking_qr, generate_pdf_ticket


class Command(BaseCommand):
    help = (
        "Move legacy QR/PDF artifacts for confirmed captured bookings into "
        "the configured persistent media storage. Safe to run more than once."
    )

    @staticmethod
    def _is_cloudinary(name):
        return str(name or "").startswith(("image:", "raw:"))

    def handle(self, *args, **options):
        if not getattr(settings, "USE_CLOUDINARY_MEDIA", False):
            raise CommandError(
                "Cloudinary credentials are not configured; no files were changed."
            )

        bookings = Booking.objects.filter(
            status="confirmed",
            paid_transaction__status="captured",
            paid_transaction__is_duplicate=False,
            paid_transaction__requires_refund=False,
            paid_transaction__refund_status="none",
        ).select_related(
            "showtime__movie",
            "showtime__theater__city",
            "paid_transaction",
        ).order_by("created_at")

        total = bookings.count()
        self.stdout.write(f"Checking {total} eligible confirmed bookings...")
        updated = 0
        failures = []

        for index, booking in enumerate(bookings.iterator(), start=1):
            old_qr = booking.qr_code.name
            old_pdf = booking.pdf_ticket.name
            needs_qr = not self._is_cloudinary(old_qr)
            needs_pdf = not self._is_cloudinary(old_pdf)

            if not needs_qr and not needs_pdf:
                self.stdout.write(f"[{index}/{total}] Already migrated: {booking.booking_id}")
                continue

            try:
                # Regenerating QR from booking data avoids depending on an
                # ephemeral Render disk or an old local QR image.
                if needs_qr:
                    generate_booking_qr(booking)
                    booking.refresh_from_db()

                # Rebuild the PDF whenever either artifact was legacy so the
                # PDF embeds the newly stored Cloudinary QR image.
                if needs_pdf or needs_qr:
                    generate_pdf_ticket(booking)
                    booking.refresh_from_db()

                if not self._is_cloudinary(booking.qr_code.name):
                    raise RuntimeError("QR code was not saved to Cloudinary")
                if not self._is_cloudinary(booking.pdf_ticket.name):
                    raise RuntimeError("PDF ticket was not saved to Cloudinary")

                updated += 1
                self.stdout.write(self.style.SUCCESS(
                    f"[{index}/{total}] Migrated: {booking.booking_id}"
                ))
            except Exception as exc:
                failures.append((booking.booking_id, str(exc)))
                self.stderr.write(self.style.ERROR(
                    f"[{index}/{total}] Failed {booking.booking_id}: {exc}"
                ))

        self.stdout.write(f"Finished: {updated} migrated, {total - updated - len(failures)} already migrated, {len(failures)} failed.")
        if failures:
            raise CommandError(
                f"{len(failures)} booking artifact migration(s) failed. "
                "Review the errors above and rerun after fixing them."
            )
