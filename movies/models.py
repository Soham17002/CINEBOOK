from django.conf import settings
from django.db import models
from decimal import Decimal
from datetime import datetime, timedelta
import uuid

from django.utils import timezone

class Genre(models.Model):
    name = models.CharField(max_length=100, unique=True)

    def __str__(self):
        return self.name


class Movie(models.Model):
    title = models.CharField(max_length=200)
    description = models.TextField()
    genre = models.ForeignKey(Genre, on_delete=models.PROTECT, related_name="movies")
    language = models.CharField(max_length=50)
    release_date = models.DateField()
    duration = models.PositiveIntegerField(help_text="Duration in minutes")
    rating = models.DecimalField(max_digits=3, decimal_places=1, default=0, help_text="Average viewer rating out of 10; maintained automatically from reviews.")
    poster = models.URLField(blank=True, max_length=500)
    trailer_url = models.URLField(blank=True, max_length=500, help_text="YouTube video URL only")
    age_certification = models.CharField(max_length=10, default="UA", choices=[("U", "U - Universal"), ("UA", "UA - Parental Guidance"), ("A", "A - Adults Only"), ("S", "S - Special Category")])
    popularity = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.title


class City(models.Model):
    name = models.CharField(max_length=100)
    state = models.CharField(max_length=100)

    class Meta:
        ordering = ["name"]
        unique_together = ("name", "state")

    def __str__(self):
        return f"{self.name}, {self.state}"


class Theater(models.Model):
    name = models.CharField(max_length=150)
    city = models.ForeignKey(City, on_delete=models.CASCADE, related_name="theaters")
    address = models.CharField(max_length=255, blank=True)

    def __str__(self):
        return f"{self.name} - {self.city.name}"


class ShowTime(models.Model):
    movie = models.ForeignKey(Movie, on_delete=models.CASCADE, related_name="showtimes")
    theater = models.ForeignKey(Theater, on_delete=models.CASCADE, related_name="showtimes")
    show_date = models.DateField()
    show_time = models.TimeField()
    ticket_price = models.DecimalField(max_digits=8, decimal_places=2)
    available_seats = models.PositiveIntegerField(default=100)

    class Meta:
        ordering = ["show_date", "show_time"]
        indexes = [
            models.Index(fields=["show_date", "show_time"], name="movies_show_date_time_idx"),
            models.Index(fields=["theater", "show_date"], name="movies_show_theater_date_idx"),
            models.Index(fields=["movie", "ticket_price"], name="movies_show_movie_price_idx"),
            models.Index(fields=["show_date", "theater"], name="show_date_theater_idx"),
        ]

    @property
    def has_finished(self):
        """Whether the scheduled movie has actually finished, not merely started."""
        local_start = timezone.make_aware(
            datetime.combine(self.show_date, self.show_time),
            timezone.get_current_timezone(),
        )
        duration = max(int(self.movie.duration or 0), 0)
        scheduled_end = local_start + timedelta(minutes=duration)
        return scheduled_end <= timezone.now()

    def __str__(self):
        return f"{self.movie.title} - {self.theater.name} - {self.show_time}"


class MovieView(models.Model):
    movie = models.ForeignKey(Movie, on_delete=models.CASCADE, related_name="views")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True)
    session_key = models.CharField(max_length=40, blank=True, null=True)
    viewed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-viewed_at"]
        indexes = [models.Index(fields=["user", "-viewed_at"], name="movies_view_user_viewed_idx"), models.Index(fields=["session_key", "-viewed_at"], name="movies_view_session_viewed_idx")]

    def __str__(self):
        return f"{self.movie.title} viewed on {self.viewed_at}"


class MovieBookingHistory(models.Model):
    """A record of a user's completed movie booking for recommendation history."""
    STATUS_CHOICES = [("confirmed", "Confirmed"), ("cancelled", "Cancelled")]

    movie = models.ForeignKey(Movie, on_delete=models.CASCADE, related_name="booking_history")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True)
    session_key = models.CharField(max_length=40, blank=True, null=True)
    tickets = models.PositiveSmallIntegerField(default=1)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="confirmed")
    booked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-booked_at"]
        verbose_name_plural = "movie booking histories"
        indexes = [models.Index(fields=["user", "-booked_at"], name="movies_mbh_user_booked_idx"), models.Index(fields=["session_key", "-booked_at"], name="movies_mbh_session_booked_idx")]

    def __str__(self):
        return f"{self.movie.title} booking ({self.status})"


class Booking(models.Model):

    BOOKING_STATUS = [
        ("pending", "Pending"),
        ("confirmed", "Confirmed"),
        ("cancelled", "Cancelled"),
    ]

    EMAIL_STATUS = [
        ("pending", "Pending"),
        ("sent", "Sent"),
        ("failed", "Failed"),
    ]

    booking_id = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cinebook_bookings"
    )

    guest_name = models.CharField(max_length=150, blank=True)
    guest_email = models.EmailField(blank=True)

    showtime = models.ForeignKey(
        ShowTime,
        on_delete=models.PROTECT,
        related_name="bookings"
    )

    screen_name = models.CharField(max_length=100, blank=True)

    seat_numbers = models.JSONField(default=list, blank=True)

    total_tickets = models.PositiveSmallIntegerField(default=1)

    total_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0
    )

    payment_reference = models.CharField(
        max_length=150,
        blank=True
    )

    status = models.CharField(
        max_length=12,
        choices=BOOKING_STATUS,
        default="pending"
    )

    email_status = models.CharField(
        max_length=10,
        choices=EMAIL_STATUS,
        default="pending"
    )
    email_attempts = models.PositiveSmallIntegerField(default=0)
    last_email_error = models.TextField(blank=True)
    last_email_attempt = models.DateTimeField(null=True, blank=True)
    email_sent_at = models.DateTimeField(null=True, blank=True)

    pdf_ticket = models.FileField(
        upload_to="tickets/%Y/%m/",
        blank=True
    )
    qr_code = models.ImageField(
        upload_to="booking_qr_codes/%Y/%m/",
        blank=True
    )

    created_at = models.DateTimeField(auto_now_add=True)

    attended = models.BooleanField(default=False, help_text="Mark only after checking the ticket holder attended the show.")
    # True while seats are temporarily held for payment; on failure/cancel they are returned once.
    seats_released = models.BooleanField(default=False)
    paid_transaction = models.OneToOneField(
        "PaymentTransaction", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="confirmed_booking",
    )
    attended_at = models.DateTimeField(null=True, blank=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "-created_at"]),
            models.Index(fields=["guest_email"]),
            models.Index(fields=["status"]),
            models.Index(fields=["created_at", "status"], name="book_created_status_idx"),
        ]
        permissions = [
            ("view_business_analytics", "Can view CINEBOOK business analytics"),
        ]

    def __str__(self):
        return f"Booking {self.booking_id}"


class SeatReservation(models.Model):
    """Unique per-showtime seat record; active holds expire after twenty minutes."""
    STATUS_CHOICES = [
        ("reserved", "Temporarily reserved"),
        ("booked", "Booked"),
        ("released", "Released / available"),
    ]

    showtime = models.ForeignKey(ShowTime, on_delete=models.CASCADE, related_name="seat_reservations")
    seat_label = models.CharField(max_length=5)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="reserved")
    owner_token = models.CharField(max_length=64, blank=True, db_index=True)
    booking = models.ForeignKey(Booking, on_delete=models.SET_NULL, null=True, blank=True, related_name="seat_reservations")
    reserved_until = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["seat_label"]
        constraints = [
            models.UniqueConstraint(fields=("showtime", "seat_label"), name="uniq_showtime_seat_label"),
        ]
        indexes = [
            models.Index(fields=("showtime", "status"), name="seat_show_status_idx"),
            models.Index(fields=("showtime", "reserved_until"), name="seat_show_expiry_idx"),
        ]

    def __str__(self):
        return f"{self.showtime_id} · {self.seat_label} ({self.status})"


class Language(models.Model):
    """Admin-managed language catalogue; Movie.language remains text for backward compatibility."""
    name = models.CharField(max_length=60, unique=True)
    code = models.CharField(max_length=12, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class CastMember(models.Model):
    name = models.CharField(max_length=150, unique=True)
    biography = models.TextField(blank=True)
    photo_url = models.URLField(blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class MovieCast(models.Model):
    movie = models.ForeignKey(Movie, on_delete=models.CASCADE, related_name="cast_credits")
    cast_member = models.ForeignKey(CastMember, on_delete=models.CASCADE, related_name="movie_credits")
    character_name = models.CharField(max_length=150, blank=True)
    credit_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["credit_order", "cast_member__name"]
        constraints = [models.UniqueConstraint(fields=["movie", "cast_member", "character_name"], name="unique_movie_cast_character")]

    def __str__(self):
        return f"{self.cast_member} ({self.movie})"


class MovieImage(models.Model):
    movie = models.ForeignKey(Movie, on_delete=models.CASCADE, related_name="gallery_images")
    image = models.ImageField(upload_to="movie_gallery/%Y/%m/", blank=True)
    image_url = models.URLField(blank=True, max_length=500, help_text="Optional direct image URL. Use either an uploaded image or an image URL.")
    caption = models.CharField(max_length=160, blank=True)
    is_primary = models.BooleanField(default=False)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["-is_primary", "order", "id"]

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.is_primary:
            MovieImage.objects.filter(movie_id=self.movie_id).exclude(pk=self.pk).update(is_primary=False)

    def __str__(self):
        return f"Image for {self.movie.title}"

    @property
    def display_url(self):
        if self.image and self.image.name:
            try:
                return self.image.url
            except ValueError:
                pass
        return self.image_url


class MovieReview(models.Model):
    movie = models.ForeignKey(Movie, on_delete=models.CASCADE, related_name="reviews")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="cinebook_reviews")
    booking = models.OneToOneField(Booking, on_delete=models.CASCADE, related_name="review")
    rating = models.PositiveSmallIntegerField(choices=[(i, f"{i}/10") for i in range(1, 11)])
    title = models.CharField(max_length=120, blank=True)
    body = models.TextField(max_length=2000)
    is_hidden = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["movie", "user"], name="unique_user_movie_review")]
        indexes = [models.Index(fields=["movie", "-created_at"], name="movies_review_movie_date_idx")]

    @property
    def verified_viewer(self):
        if not (self.booking_id and self.booking.attended and self.booking.status == "confirmed"):
            return False
        return self.booking.showtime.has_finished

    def save(self, *args, **kwargs):
        if self.booking_id:
            self.movie_id = self.booking.showtime.movie_id
            self.user_id = self.booking.user_id
        super().save(*args, **kwargs)
        self.refresh_movie_rating()

    def delete(self, *args, **kwargs):
        movie_id = self.movie_id
        result = super().delete(*args, **kwargs)
        MovieReview.refresh_rating_for_movie(movie_id)
        return result

    def refresh_movie_rating(self):
        MovieReview.refresh_rating_for_movie(self.movie_id)

    @staticmethod
    def refresh_rating_for_movie(movie_id):
        from django.db.models import Avg
        average = MovieReview.objects.filter(movie_id=movie_id, is_hidden=False).aggregate(value=Avg("rating"))["value"]
        average = Decimal(str(average or 0)).quantize(Decimal("0.1"))
        Movie.objects.filter(pk=movie_id).update(rating=average)

    def __str__(self):
        return f"{self.movie.title} review by {self.user}"


class ReviewReport(models.Model):
    REASONS = [("spam", "Spam"), ("abuse", "Abusive or hateful"), ("spoiler", "Unmarked spoiler"), ("other", "Other")]
    review = models.ForeignKey(MovieReview, on_delete=models.CASCADE, related_name="reports")
    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="cinebook_review_reports")
    reason = models.CharField(max_length=12, choices=REASONS)
    details = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    is_resolved = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["review", "reporter"], name="unique_review_reporter")]

    def __str__(self):
        return f"Report #{self.pk} on review #{self.review_id}"


class PaymentTransaction(models.Model):
    """One Razorpay order/payment attempt. Multiple attempts may belong to one booking."""
    STATUS_CHOICES = [
        ("created", "Created"),
        ("authorized", "Authorized"),
        ("captured", "Captured"),
        ("failed", "Failed"),
        ("cancelled", "Cancelled"),
        ("expired", "Expired"),
    ]

    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name="payment_transactions")
    provider = models.CharField(max_length=20, default="razorpay")
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="created")
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=8, default="INR")
    razorpay_order_id = models.CharField(max_length=80, unique=True)
    razorpay_payment_id = models.CharField(max_length=80, unique=True, null=True, blank=True)
    error_code = models.CharField(max_length=120, blank=True)
    error_description = models.TextField(blank=True)
    raw_response = models.JSONField(default=dict, blank=True)
    is_duplicate = models.BooleanField(default=False, help_text="Payment captured after this booking was already paid or its seats were released.")
    requires_refund = models.BooleanField(default=False, help_text="A captured payment could not be applied to a seat reservation and needs manual refund review.")
    duplicate_note = models.TextField(blank=True)
    REFUND_STATUS_CHOICES = [
        ("none", "No refund"),
        ("pending", "Refund pending"),
        ("processed", "Refund processed"),
        ("failed", "Refund failed"),
    ]
    refund_status = models.CharField(max_length=12, choices=REFUND_STATUS_CHOICES, default="none", db_index=True)
    refund_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    refund_reference = models.CharField(max_length=100, blank=True)
    refunded_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField()
    failure_release_at = models.DateTimeField(null=True, blank=True, help_text="Seat release time after a failed payment, allowing gateway-side retries to finish first.")
    captured_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["booking", "status"], name="movies_pay_book_status_idx"),
            models.Index(fields=["status", "captured_at"], name="pay_capture_status_idx"),
            models.Index(fields=["refund_status", "captured_at"], name="pay_refund_capture_idx"),
            models.Index(fields=["refund_status", "refunded_at"], name="pay_refund_date_idx"),
        ]

    def __str__(self):
        return f"{self.provider.title()} {self.razorpay_order_id} ({self.status})"


class PaymentWebhookEvent(models.Model):
    """Verified webhook inbox; event_id uniqueness makes repeated deliveries harmless."""
    event_id = models.CharField(max_length=120, unique=True)
    event_type = models.CharField(max_length=80)
    payload = models.JSONField(default=dict, blank=True)
    processed = models.BooleanField(default=False)
    processing_error = models.TextField(blank=True)
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-received_at"]

    def __str__(self):
        return f"{self.event_type} ({self.event_id})"
