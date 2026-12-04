from django.contrib import admin, messages
from django import forms
from django.utils import timezone
admin.site.site_header = "CINEBOOK Administration"
admin.site.site_title = "CINEBOOK Admin"
admin.site.index_title = "Cinema booking management"
from .models import (
    Booking, CastMember, City, Genre, Language, Movie, MovieBookingHistory,
    MovieCast, MovieImage, MovieReview, MovieView, ReviewReport, ShowTime, Theater,
    PaymentTransaction, PaymentWebhookEvent, SeatReservation,
)


class MovieAdminForm(forms.ModelForm):
    language = forms.ChoiceField(choices=(), help_text="Manage available choices in the Languages section of Django Admin.")

    class Meta:
        model = Movie
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        choices = list(Language.objects.order_by("name").values_list("name", "name"))
        current = getattr(self.instance, "language", "")
        if current and current not in dict(choices):
            choices.append((current, current))
        self.fields["language"].choices = [("", "---------")] + choices


class MovieImageInline(admin.TabularInline):
    model = MovieImage
    extra = 2
    fields = ("image", "image_url", "caption", "is_primary", "order")
    verbose_name = "Gallery image (add 2 or more for a gallery)"
    verbose_name_plural = "Movie gallery images — upload an image OR paste a direct image URL"


class MovieCastInline(admin.TabularInline):
    model = MovieCast
    extra = 1
    autocomplete_fields = ("cast_member",)


@admin.register(Movie)
class MovieAdmin(admin.ModelAdmin):
    form = MovieAdminForm
    list_display = ("title", "genre", "language", "release_date", "age_certification", "rating", "popularity")
    list_filter = ("genre", "language", "age_certification", "release_date")
    search_fields = ("title", "description")
    list_editable = ("popularity",)
    readonly_fields = ("created_at",)
    inlines = (MovieCastInline, MovieImageInline)
    fieldsets = (
        ("Movie details", {"fields": ("title", "description", "genre", "language", "release_date", "duration", "age_certification")}),
        ("Media", {"fields": ("poster", "trailer_url"), "description": "Paste a YouTube watch/share URL in Trailer URL. Gallery images are added in the inline section below."}),
        ("Discovery", {"fields": ("rating", "popularity", "created_at")}),
    )


@admin.register(Genre)
class GenreAdmin(admin.ModelAdmin):
    search_fields = ("name",)


@admin.register(Language)
class LanguageAdmin(admin.ModelAdmin):
    list_display = ("name", "code")
    search_fields = ("name", "code")


@admin.register(CastMember)
class CastMemberAdmin(admin.ModelAdmin):
    list_display = ("name",)
    search_fields = ("name",)


@admin.register(MovieCast)
class MovieCastAdmin(admin.ModelAdmin):
    list_display = ("movie", "cast_member", "character_name", "credit_order")
    search_fields = ("movie__title", "cast_member__name", "character_name")
    autocomplete_fields = ("movie", "cast_member")


@admin.register(MovieImage)
class MovieImageAdmin(admin.ModelAdmin):
    list_display = ("movie", "caption", "is_primary", "order", "image_url")
    list_filter = ("is_primary",)
    search_fields = ("movie__title", "caption")


@admin.register(City)
class CityAdmin(admin.ModelAdmin):
    list_display = ("name", "state")
    search_fields = ("name", "state")


@admin.register(Theater)
class TheaterAdmin(admin.ModelAdmin):
    list_display = ("name", "city", "address")
    list_filter = ("city",)
    search_fields = ("name", "city__name", "address")


@admin.register(ShowTime)
class ShowTimeAdmin(admin.ModelAdmin):
    list_display = ("movie", "theater", "show_date", "show_time", "ticket_price", "available_seats")
    list_filter = ("show_date", "theater__city", "theater")
    search_fields = ("movie__title", "theater__name")
    date_hierarchy = "show_date"


@admin.register(MovieView)
class MovieViewAdmin(admin.ModelAdmin):
    list_display = ("movie", "user", "viewed_at")
    list_filter = ("viewed_at",)
    search_fields = ("movie__title", "user__username")


@admin.register(MovieBookingHistory)
class MovieBookingHistoryAdmin(admin.ModelAdmin):
    list_display = ("movie", "user", "session_key", "tickets", "status", "booked_at")
    list_filter = ("status", "booked_at")
    search_fields = ("movie__title", "user__username", "session_key")


def sync_confirmed_booking_history(booking):
    """Keep Task 1 recommendation history in sync when Task 2 booking is confirmed."""
    if not booking.user_id or booking.status != "confirmed" or not booking.paid_transaction_id:
        return
    history = MovieBookingHistory.objects.filter(
        movie_id=booking.showtime.movie_id,
        user_id=booking.user_id,
        status="confirmed",
    ).first()
    if history:
        history.tickets = booking.total_tickets
        history.save(update_fields=["tickets"])
    else:
        MovieBookingHistory.objects.create(
            movie_id=booking.showtime.movie_id,
            user_id=booking.user_id,
            tickets=booking.total_tickets,
            status="confirmed",
        )


def mark_attendance_verified(modeladmin, request, queryset):
    """Only mark attendance after the full scheduled movie duration has elapsed."""
    verified_at = timezone.now()
    count = 0
    bookings = queryset.filter(status="confirmed", attended=False).select_related(
        "showtime__movie"
    )
    for booking in bookings:
        if booking.showtime.has_finished:
            Booking.objects.filter(pk=booking.pk, status="confirmed", attended=False).update(
                attended=True,
                attended_at=verified_at,
            )
            count += 1
    modeladmin.message_user(
        request,
        f"Attendance verified for {count} completed booking(s). Shows still in progress were left unverified.",
        messages.SUCCESS,
    )
mark_attendance_verified.short_description = "Verify attendance for selected completed bookings"


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = ("booking_id", "user", "guest_email", "showtime", "seat_numbers", "total_tickets", "total_amount", "status", "payment_state", "attended", "email_status", "email_attempts", "created_at")
    list_filter = ("status", "attended", "email_status", "created_at")
    search_fields = ("booking_id", "user__username", "guest_name", "guest_email", "payment_reference")
    readonly_fields = ("booking_id", "seat_numbers", "status", "paid_transaction", "seats_released", "payment_reference", "email_attempts", "last_email_error", "last_email_attempt", "email_sent_at", "created_at", "updated_at")
    actions = (mark_attendance_verified,)

    @admin.display(description="Payment")
    def payment_state(self, obj):
        return obj.paid_transaction.status if obj.paid_transaction_id else obj.payment_transactions.order_by("-created_at").values_list("status", flat=True).first() or "not started"

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        # Booking status is read-only here; only a verified captured payment may confirm it.


@admin.register(MovieReview)
class MovieReviewAdmin(admin.ModelAdmin):
    list_display = ("movie", "user", "rating", "verified_viewer", "is_hidden", "created_at", "report_count")
    list_filter = ("rating", "is_hidden", "created_at")
    search_fields = ("movie__title", "user__username", "body")
    readonly_fields = ("movie", "user", "booking", "created_at", "updated_at")
    actions = ("hide_reviews", "show_reviews")

    @admin.display(boolean=True, description="Verified viewer")
    def verified_viewer(self, obj):
        return obj.verified_viewer

    @admin.display(description="Reports")
    def report_count(self, obj):
        return obj.reports.count()

    @admin.action(description="Hide selected reviews")
    def hide_reviews(self, request, queryset):
        movie_ids = list(queryset.values_list("movie_id", flat=True).distinct())
        queryset.update(is_hidden=True)
        for movie_id in movie_ids:
            MovieReview.refresh_rating_for_movie(movie_id)

    @admin.action(description="Show selected reviews")
    def show_reviews(self, request, queryset):
        movie_ids = list(queryset.values_list("movie_id", flat=True).distinct())
        queryset.update(is_hidden=False)
        for movie_id in movie_ids:
            MovieReview.refresh_rating_for_movie(movie_id)


@admin.register(ReviewReport)
class ReviewReportAdmin(admin.ModelAdmin):
    list_display = ("review", "reporter", "reason", "is_resolved", "created_at")
    list_filter = ("reason", "is_resolved", "created_at")
    search_fields = ("review__movie__title", "reporter__username", "details")
    actions = ("mark_resolved",)

    @admin.action(description="Mark selected reports resolved")
    def mark_resolved(self, request, queryset):
        queryset.update(is_resolved=True)


@admin.register(PaymentTransaction)
class PaymentTransactionAdmin(admin.ModelAdmin):
    list_display = (
        "razorpay_order_id", "razorpay_payment_id", "booking", "amount",
        "currency", "status", "is_duplicate", "requires_refund",
        "refund_status", "refund_amount", "refunded_at", "created_at",
    )
    list_filter = (
        "status", "is_duplicate", "requires_refund", "refund_status",
        "created_at", "refunded_at",
    )
    search_fields = (
        "razorpay_order_id", "razorpay_payment_id", "booking__booking_id",
        "booking__guest_email", "refund_reference",
    )
    readonly_fields = tuple(
        field.name for field in PaymentTransaction._meta.fields
        if field.name not in {"refund_status", "refund_amount", "refund_reference", "refunded_at"}
    )
    fieldsets = (
        ("Payment record (read-only gateway data)", {
            "fields": tuple(
                field.name for field in PaymentTransaction._meta.fields
                if field.name not in {"refund_status", "refund_amount", "refund_reference", "refunded_at"}
            )
        }),
        ("Refund tracking (update only after verifying the gateway refund)", {
            "fields": ("refund_status", "refund_amount", "refund_reference", "refunded_at")
        }),
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        if obj.refund_status == "processed" and obj.refunded_at is None:
            obj.refunded_at = timezone.now()
        super().save_model(request, obj, form, change)


@admin.register(PaymentWebhookEvent)
class PaymentWebhookEventAdmin(admin.ModelAdmin):
    list_display = ("event_id", "event_type", "processed", "received_at", "processed_at")
    list_filter = ("event_type", "processed", "received_at")
    search_fields = ("event_id", "event_type")
    readonly_fields = tuple(field.name for field in PaymentWebhookEvent._meta.fields)


@admin.register(SeatReservation)
class SeatReservationAdmin(admin.ModelAdmin):
    list_display = ("showtime", "seat_label", "status", "booking", "reserved_until", "updated_at")
    list_filter = ("status", "showtime__show_date", "showtime__theater")
    search_fields = ("seat_label", "booking__booking_id", "showtime__movie__title")
    readonly_fields = ("showtime", "seat_label", "status", "owner_token", "booking", "reserved_until", "created_at", "updated_at")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
