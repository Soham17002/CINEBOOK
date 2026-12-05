
from django.core.mail import EmailMultiAlternatives
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login as auth_login
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.utils.html import strip_tags
from django.utils.timezone import now
from django.http import FileResponse, Http404
import logging
from datetime import timedelta
import qrcode
from io import BytesIO
from django.core.files.base import ContentFile
from django.urls import reverse
from django.shortcuts import render, get_object_or_404, redirect
from .models import Movie, Booking, MovieReview, ReviewReport
from .forms import BookingForm, MovieReviewForm, CinebookRegistrationForm
from decimal import Decimal, InvalidOperation
from django.db import transaction, OperationalError
from django.db.models import F
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
import json
import copy

from django.core.paginator import Paginator
from django.db.models import OuterRef, Q, Subquery, Count
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_time

from .models import City, Genre, Movie, MovieBookingHistory, MovieView, ShowTime, Theater, PaymentTransaction, PaymentWebhookEvent, SeatReservation
from .payment_services import (
    PaymentGatewayError, amount_to_paise, capture_authorized_payment, create_payment_attempt, get_captured_payment_for_order,
    locate_transaction_for_order, mark_attempt_authorized, mark_attempt_captured, mark_attempt_failed, release_booking_seats_locked, razorpay_api_request,
    razorpay_is_configured, verify_checkout_signature, verify_webhook_signature,
)
from .seat_services import SEAT_ROWS, SEATS_PER_ROW, HOLD_SECONDS, expire_showtime_holds, reserve_seats, release_owner_holds, valid_seat_labels


def get_session_key(request):
    if not request.session.session_key:
        request.session.create()
    return request.session.session_key


def track_movie_view(request, movie):
    session_key = get_session_key(request)
    identity = {"user": request.user} if request.user.is_authenticated else {"session_key": session_key}
    # Keep one recent-view row per movie and refresh its timestamp on repeat visits.
    view, created = MovieView.objects.get_or_create(
        movie=movie,
        defaults={
            "user": request.user if request.user.is_authenticated else None,
            "session_key": session_key,
        },
        **identity,
    )
    if not created:
        MovieView.objects.filter(pk=view.pk).update(viewed_at=timezone.now())


def _history_query(request, model):
    if request.user.is_authenticated:
        return model.objects.filter(user=request.user)
    session_key = request.session.session_key
    if session_key:
        return model.objects.filter(session_key=session_key)
    return model.objects.none()


def get_recommendations(request):
    # Fetch a bounded history window and eager-load related movies/genres.
    recent_views = list(
        _history_query(request, MovieView)
        .select_related("movie", "movie__genre")
        .order_by("-viewed_at")[:60]
    )
    recent_bookings = list(
        _history_query(request, MovieBookingHistory)
        .filter(status="confirmed")
        .select_related("movie", "movie__genre")
        .order_by("-booked_at")[:30]
    )

    recently_viewed, viewed_ids = [], set()
    for entry in recent_views:
        if entry.movie_id not in viewed_ids:
            recently_viewed.append(entry.movie)
            viewed_ids.add(entry.movie_id)
        if len(recently_viewed) == 6:
            break

    # All previously booked movies are excluded from recommendations.
    # Only confirmed bookings are used to determine preferred genres.
    all_booking_ids = set(
        _history_query(request, MovieBookingHistory)
        .values_list("movie_id", flat=True)
    )

    excluded_ids = viewed_ids | all_booking_ids

    # Booking genres take priority, followed by recently viewed genres.
    preferred_genres = []
    for entry in recent_bookings + recent_views:
        genre_id = entry.movie.genre_id
        if genre_id not in preferred_genres:
            preferred_genres.append(genre_id)
        if len(preferred_genres) == 5:
            break

    recommendations = Movie.objects.none()
    if preferred_genres:
        recommendations = Movie.objects.filter(genre_id__in=preferred_genres).exclude(
            id__in=excluded_ids
        ).select_related("genre").order_by("-rating", "-popularity")[:6]

    recommendations = list(recommendations)
    if not recommendations:
        recommendations = list(
            Movie.objects.exclude(id__in=excluded_ids).select_related(
                "genre"
            ).order_by("-popularity", "-rating")[:6]
        )

    return recently_viewed, recommendations


# Trailer defaults for the sample movie catalogue. Admin-entered URLs always take precedence.
# These are public YouTube trailer uploads; admins can replace them with their preferred official version.
DEFAULT_TRAILERS = {
    "interstellar": "https://www.youtube.com/watch?v=zSWdZVtXT7E",
    "inception": "https://www.youtube.com/watch?v=YoHD9XEInc0",
    "avatar": "https://www.youtube.com/watch?v=5PSNL1qE6VY",
    "avengers: endgame": "https://www.youtube.com/watch?v=TcMBFSGVi1c",
    "the dark knight": "https://www.youtube.com/watch?v=EXeTwQWrcwY",
    "3 idiots": "https://www.youtube.com/watch?v=xvszmNXdM4w",
    "brahmastra: part one – shiva": "https://www.youtube.com/watch?v=sWpm-RsRmWA",
    "brahmastra: part one - shiva": "https://www.youtube.com/watch?v=sWpm-RsRmWA",
    "jawan": "https://www.youtube.com/watch?v=COv52Qyctws",
}


def default_trailer_for(movie):
    normalized_title = " ".join(movie.title.casefold().split())
    return DEFAULT_TRAILERS.get(normalized_title, "")


def _safe_positive_int(value):
    try:
        number = int(value)
        return str(number) if number > 0 else ""
    except (TypeError, ValueError):
        return ""


def _future_showtimes():
    """Only shows that have not started and still have seats are bookable."""
    today = timezone.localdate()
    local_time = timezone.localtime().time().replace(tzinfo=None)
    return ShowTime.objects.filter(available_seats__gt=0).filter(
        Q(show_date__gt=today) | Q(show_date=today, show_time__gt=local_time)
    )


def home(request):
    query = request.GET.get("q", "").strip()[:100]
    selected_genre = _safe_positive_int(request.GET.get("genre", ""))
    selected_language = request.GET.get("language", "").strip()[:50]
    selected_release_year = request.GET.get("release_year", "").strip()
    if not (selected_release_year.isdigit() and len(selected_release_year) == 4):
        selected_release_year = ""

    selected_release_date = request.GET.get("release_date", "").strip()
    if selected_release_date and not parse_date(selected_release_date):
        selected_release_date = ""

    selected_rating = request.GET.get("rating_min", "").strip()
    try:
        rating_value = Decimal(selected_rating) if selected_rating else None
        if rating_value is not None and (rating_value < 0 or rating_value > 10):
            selected_rating = ""
            rating_value = None
    except (InvalidOperation, TypeError, ValueError):
        selected_rating = ""
        rating_value = None

    selected_city = _safe_positive_int(request.GET.get("city", ""))
    selected_theater = _safe_positive_int(request.GET.get("theater", ""))

    selected_date = request.GET.get("show_date", "").strip()
    if selected_date and not parse_date(selected_date):
        selected_date = ""

    selected_time = request.GET.get("show_time", "").strip()
    parsed_show_time = parse_time(selected_time) if selected_time else None
    if selected_time and parsed_show_time is None:
        selected_time = ""

    sort_by = request.GET.get("sort", "popularity")
    if sort_by not in {"popularity", "rating", "newest", "price_low", "price_high"}:
        sort_by = "popularity"

    available_shows = _future_showtimes()
    movies = Movie.objects.select_related("genre").all()
    genres = Genre.objects.all()
    cities = City.objects.filter(
        pk__in=Theater.objects.filter(showtimes__in=available_shows).values("city_id")
    ).distinct()
    theaters = Theater.objects.filter(showtimes__in=available_shows).select_related("city").distinct()
    if selected_city:
        theaters = theaters.filter(city_id=selected_city)
        if not cities.filter(pk=selected_city).exists():
            selected_city = ""
            theaters = Theater.objects.filter(showtimes__in=available_shows).select_related("city").distinct()

    if selected_theater and not theaters.filter(pk=selected_theater).exists():
        selected_theater = ""

    languages = Movie.objects.values_list("language", flat=True).distinct().order_by("language")
    release_years = Movie.objects.dates("release_date", "year", order="DESC")
    show_times = available_shows.order_by().values_list("show_time", flat=True).distinct().order_by("show_time")

    if query:
        movies = movies.filter(Q(title__icontains=query) | Q(description__icontains=query))
    if selected_genre:
        movies = movies.filter(genre_id=selected_genre)
    if selected_language:
        movies = movies.filter(language=selected_language)
    if selected_release_year:
        movies = movies.filter(release_date__year=int(selected_release_year))
    if selected_release_date:
        movies = movies.filter(release_date=parse_date(selected_release_date))
    if rating_value is not None:
        movies = movies.filter(rating__gte=rating_value)

    matching_shows = available_shows.filter(movie_id=OuterRef("pk"))
    if selected_city:
        matching_shows = matching_shows.filter(theater__city_id=int(selected_city))
    if selected_theater:
        matching_shows = matching_shows.filter(theater_id=int(selected_theater))
    if selected_date:
        matching_shows = matching_shows.filter(show_date=parse_date(selected_date))
    if parsed_show_time and selected_time:
        matching_shows = matching_shows.filter(show_time=parsed_show_time)

    if any((selected_city, selected_theater, selected_date, selected_time)):
        movies = movies.filter(pk__in=matching_shows.values("movie_id")).distinct()

    movies = movies.annotate(
        lowest_price=Subquery(matching_shows.order_by("ticket_price").values("ticket_price")[:1]),
        highest_price=Subquery(matching_shows.order_by("-ticket_price").values("ticket_price")[:1]),
    )

    sort_options = {
        "popularity": "-popularity",
        "rating": "-rating",
        "newest": "-release_date",
    }
    if sort_by == "price_low":
        movies = movies.order_by("lowest_price", "-popularity", "title")
    elif sort_by == "price_high":
        movies = movies.order_by("-highest_price", "-popularity", "title")
    else:
        movies = movies.order_by(sort_options.get(sort_by, "-popularity"), "title")

    paginator = Paginator(movies, 6)
    result_count = paginator.count
    page_obj = paginator.get_page(request.GET.get("page"))
    query_params = request.GET.copy()
    query_params.pop("page", None)
    recently_viewed, recommendations = get_recommendations(request)

    context = {
        "movies": page_obj.object_list,
        "query": query,
        "genres": genres,
        "selected_genre": selected_genre,
        "languages": languages,
        "selected_language": selected_language,
        "release_years": release_years,
        "selected_release_year": selected_release_year,
        "selected_release_date": selected_release_date,
        "selected_rating": selected_rating,
        "cities": cities,
        "selected_city": selected_city,
        "theaters": theaters,
        "selected_theater": selected_theater,
        "selected_date": selected_date,
        "show_times": show_times,
        "selected_time": selected_time,
        "sort_by": sort_by,
        "result_count": result_count,
        "page_obj": page_obj,
        "base_query": query_params.urlencode(),
        "recently_viewed": recently_viewed,
        "recommendations": recommendations,
    }
    return render(request, "home.html", context)


def _showtime_has_finished(showtime):
    """Use the scheduled end of the full movie, not just its start time."""
    return showtime.has_finished


def _showtime_is_upcoming(showtime):
    """A show can be booked or retried only before its start time in local time."""
    today = timezone.localdate()
    local_time = timezone.localtime().time().replace(tzinfo=None)
    return showtime.show_date > today or (
        showtime.show_date == today and showtime.show_time > local_time
    )


def _safe_youtube_embed(url):
    """Return a privacy-enhanced YouTube embed URL only for recognized YouTube URLs."""
    from urllib.parse import urlparse, parse_qs
    import re
    if not url:
        return ""
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    if host not in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "youtube-nocookie.com", "www.youtube-nocookie.com"}:
        return ""
    video_id = ""
    if host == "youtu.be":
        video_id = parsed.path.strip("/").split("/")[0]
    elif parsed.path == "/watch":
        video_id = parse_qs(parsed.query).get("v", [""])[0]
    else:
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) >= 2 and parts[0] in {"embed", "shorts", "live"}:
            video_id = parts[1]
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        return ""
    return f"https://www.youtube-nocookie.com/embed/{video_id}?rel=0"


def movie_detail(request, movie_id):
    movie = get_object_or_404(
        Movie.objects.select_related("genre").prefetch_related(
            "gallery_images", "cast_credits__cast_member"
        ),
        id=movie_id,
    )
    track_movie_view(request, movie)

    user_review = None
    eligible_booking = None
    booking_needs_attendance = False
    user_booking = None
    user_booking_state = "none"
    confirmed_upcoming = False

    if request.user.is_authenticated:
        user_review = MovieReview.objects.filter(
            movie=movie, user=request.user
        ).select_related("booking__showtime__movie").first()

        user_bookings = Booking.objects.filter(
            user=request.user, showtime__movie=movie
        ).select_related("showtime__movie").order_by("-created_at")
        user_booking = user_bookings.first()

        if user_booking:
            if user_booking.status == "pending":
                user_booking_state = "pending"
            elif user_booking.status == "cancelled":
                user_booking_state = "cancelled"
            elif user_booking.status == "confirmed":
                user_booking_state = "confirmed"

        if user_review and user_review.booking and user_review.booking.status == "confirmed" and user_review.booking.attended and _showtime_has_finished(user_review.booking.showtime):
            eligible_booking = user_review.booking
        else:
            attended_bookings = user_bookings.filter(
                status="confirmed", attended=True
            )
            for booking_candidate in attended_bookings:
                if _showtime_has_finished(booking_candidate.showtime):
                    eligible_booking = booking_candidate
                    break

        if not user_review and not eligible_booking:
            confirmed_bookings = user_bookings.filter(
                status="confirmed", attended=False
            )
            for booking_candidate in confirmed_bookings:
                if _showtime_has_finished(booking_candidate.showtime):
                    booking_needs_attendance = True
                    break
            if not booking_needs_attendance:
                for booking_candidate in user_bookings.filter(status="confirmed"):
                    if not _showtime_has_finished(booking_candidate.showtime):
                        confirmed_upcoming = True
                        break

    review_form = MovieReviewForm(instance=user_review)
    if request.method == "POST":
        if not request.user.is_authenticated:
            messages.info(request, "Please sign in to submit a verified review.")
            return redirect("login")

        if user_review:
            review_form = MovieReviewForm(request.POST, instance=user_review)
            booking_for_review = user_review.booking
            if not (
                booking_for_review
                and booking_for_review.status == "confirmed"
                and booking_for_review.attended
                and _showtime_has_finished(booking_for_review.showtime)
            ):
                messages.error(request, "Your review booking is not currently verified.")
                return redirect("movie_detail", movie_id=movie.id)
        else:
            review_form = MovieReviewForm(request.POST)
            booking_for_review = eligible_booking

        if not booking_for_review:
            messages.error(
                request,
                "Review unlocks after your registered-account booking is confirmed, the showtime has ended, and attendance is verified by CINEBOOK staff.",
            )
            return redirect("movie_detail", movie_id=movie.id)

        if review_form.is_valid():
            review = review_form.save(commit=False)
            review.movie = movie
            review.user = request.user
            review.booking = booking_for_review
            review.save()
            messages.success(request, "Your review has been saved.")
            return redirect("movie_detail", movie_id=movie.id)

    similar_movies = Movie.objects.filter(
        genre=movie.genre, language__iexact=movie.language
    ).exclude(pk=movie.pk).order_by("-rating", "-popularity")[:6]
    recent_views_since = timezone.now() - timedelta(days=30)
    trending_movies = Movie.objects.annotate(
        recent_view_count=Count(
            "views",
            filter=Q(views__viewed_at__gte=recent_views_since),
            distinct=True,
        )
    ).exclude(pk=movie.pk).order_by(
        "-recent_view_count", "-popularity", "-rating"
    )[:6]
    recently_released = Movie.objects.filter(
        release_date__lte=timezone.localdate()
    ).exclude(pk=movie.pk).order_by("-release_date", "-popularity")[:6]
    reviews = movie.reviews.filter(is_hidden=False).select_related("user", "booking")

    trailer_url = (movie.trailer_url or "").strip() or default_trailer_for(movie)
    youtube_embed_url = _safe_youtube_embed(trailer_url)
    context = {
        "movie": movie,
        "similar_movies": similar_movies,
        "trending_movies": trending_movies,
        "recently_released": recently_released,
        "reviews": reviews,
        "user_review": user_review,
        "review_form": review_form,
         "can_review": bool(
            request.user.is_authenticated
            and (
                (user_review and user_review.booking and user_review.booking.verified_viewer)
                or eligible_booking
            )
        ),
        "review_booking": eligible_booking,
        "booking_needs_attendance": booking_needs_attendance,
        "user_booking": user_booking,
        "user_booking_state": user_booking_state,
        "confirmed_upcoming": confirmed_upcoming,
        "youtube_embed_url": youtube_embed_url,
        "trailer_watch_url": trailer_url if youtube_embed_url else "",
    }
    return render(request, "movie_detail.html", context)


@require_POST
def report_review(request, review_id):
    if not request.user.is_authenticated:
        messages.info(request, "Please sign in to report a review.")
        return redirect("login")
    review = get_object_or_404(MovieReview, pk=review_id, is_hidden=False)
    if review.user_id == request.user.id:
        messages.error(request, "You cannot report your own review.")
        return redirect("movie_detail", movie_id=review.movie_id)
    reason = request.POST.get("reason", "other")
    valid_reasons = {choice[0] for choice in ReviewReport.REASONS}
    if reason not in valid_reasons:
        reason = "other"
    report, created = ReviewReport.objects.get_or_create(
        review=review, reporter=request.user,
        defaults={"reason": reason, "details": request.POST.get("details", "")[:500]},
    )
    messages.success(request, "Thank you. The review has been reported for moderation." if created else "You have already reported this review.")
    return redirect("movie_detail", movie_id=review.movie_id)


def edit_review(request, review_id):
    if not request.user.is_authenticated:
        messages.info(request, "Please sign in to edit your review.")
        return redirect("login")
    review = get_object_or_404(MovieReview, pk=review_id, user=request.user)
    if request.method == "POST":
        form = MovieReviewForm(request.POST, instance=review)
        if form.is_valid():
            form.save()
            messages.success(request, "Your review has been updated.")
            return redirect("movie_detail", movie_id=review.movie_id)
    else:
        form = MovieReviewForm(instance=review)
    return render(request, "review_edit.html", {"form": form, "review": review})


def movie_suggestions(request):
    query = request.GET.get("q", "").strip()
    if len(query) < 2:
        return JsonResponse({"results": []})
    movies = Movie.objects.filter(title__icontains=query).order_by("-popularity")[:6]
    return JsonResponse({
        "results": [{"title": movie.title, "poster": movie.poster, "rating": str(movie.rating)} for movie in movies]
    })



def generate_booking_qr(booking, request=None):
    """Create one QR image from request host or configured public base URL."""
    verification_path = reverse(
        "verify_booking", kwargs={"booking_id": booking.booking_id}
    )
    if request is not None:
        verification_url = request.build_absolute_uri(verification_path)
    else:
        from urllib.parse import urljoin
        verification_url = urljoin(getattr(settings, "CINEBOOK_PUBLIC_BASE_URL", "http://127.0.0.1:8000"), verification_path.lstrip("/"))
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_H,
        box_size=10,
        border=4,
    )
    qr.add_data(verification_url)
    qr.make(fit=True)
    image = qr.make_image(fill_color="black", back_color="white")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    booking.qr_code.save(
        f"booking_{booking.booking_id}.png",
        ContentFile(buffer.getvalue()),
        save=True,
    )


def generate_pdf_ticket(booking):
    """Generate a compact downloadable PDF ticket and store it on the booking."""
    from reportlab.lib.pagesizes import A6
    from reportlab.pdfgen import canvas
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A6)
    width, height = A6
    y = height - 34
    pdf.setTitle(f"CINEBOOK Ticket {booking.booking_id}")
    pdf.setFont("Helvetica-Bold", 17)
    pdf.drawString(22, y, "CINEBOOK")
    y -= 24
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(22, y, "MOVIE TICKET / BOOKING RECEIPT")
    y -= 22
    pdf.setFont("Helvetica", 9)
    theater = booking.showtime.theater
    rows = [
        ("Booking ID", str(booking.booking_id)),
        ("Movie", booking.showtime.movie.title),
        ("Theatre", theater.name),
        ("City", theater.city.name),
        ("Date", str(booking.showtime.show_date)),
        ("Time", str(booking.showtime.show_time)),
        ("Tickets", str(booking.total_tickets)),
        ("Seats", ", ".join(booking.seat_numbers) if booking.seat_numbers else "Assigned at venue"),
        ("Amount", f"INR {booking.total_amount}"),
        ("Status", booking.get_status_display()),
    ]
    for label, value in rows:
        pdf.setFont("Helvetica-Bold", 8)
        pdf.drawString(22, y, f"{label}:")
        pdf.setFont("Helvetica", 8)
        pdf.drawString(90, y, str(value)[:48])
        y -= 14
    if booking.qr_code:
        try:
            from reportlab.lib.utils import ImageReader
            with booking.qr_code.open("rb") as image_file:
                pdf.drawImage(ImageReader(image_file), 22, 18, width=82, height=82,
                              preserveAspectRatio=True, mask="auto")
            pdf.setFont("Helvetica", 7)
            pdf.drawString(112, 55, "Scan QR to verify booking")
        except Exception:
            logger.exception("Could not embed QR in PDF for booking %s", booking.booking_id)
    pdf.setFont("Helvetica-Oblique", 6)
    pdf.drawString(22, 10, "Pending booking is not proof of payment.")
    pdf.save()
    booking.pdf_ticket.save(
        f"CINEBOOK_{booking.booking_id}.pdf",
        ContentFile(buffer.getvalue()),
        save=True,
    )


def send_booking_confirmation_email(booking):
    """Send branded HTML confirmation; update delivery metadata on every attempt."""
    recipient = booking.guest_email or (booking.user.email if booking.user else "")
    booking.email_attempts += 1
    booking.last_email_attempt = now()
    booking.last_email_error = ""
    if not recipient:
        booking.email_status = "failed"
        booking.last_email_error = "No recipient email address is available."
        booking.save(update_fields=["email_attempts", "last_email_attempt", "email_status", "last_email_error", "updated_at"])
        return False

    movie = booking.showtime.movie
    theater = booking.showtime.theater
    subject_label = "Booking Confirmed" if booking.status == "confirmed" else "Booking Received"
    subject = f"CINEBOOK {subject_label} - {booking.booking_id}"
    name = booking.guest_name or "Movie Lover"
    rows = [
        ("Booking ID", booking.booking_id), ("Movie", movie.title),
        ("Theatre", theater.name), ("City", theater.city.name),
        ("Show date", booking.showtime.show_date),
        ("Show time", booking.showtime.show_time),
        ("Tickets", booking.total_tickets),
        ("Seats", ", ".join(booking.seat_numbers) if booking.seat_numbers else "Assigned at venue"),
        ("Total amount", f"₹{booking.total_amount}"),
        ("Status", booking.get_status_display()),
    ]
    details = "".join(
        f'<tr><td style="padding:9px;border-bottom:1px solid #333;color:#aaa">{label}</td>'
        f'<td style="padding:9px;border-bottom:1px solid #333;color:#fff;text-align:right">{value}</td></tr>'
        for label, value in rows
    )
    if booking.status == "confirmed":
        heading = f"Booking confirmed, {name}!"
        status_message = "Your booking has been confirmed. Keep your QR code and PDF ticket ready for entry."
        payment_message = "Booking confirmed. Please retain your ticket and booking reference."
    else:
        heading = f"Booking received, {name}!"
        status_message = "Your booking request has been recorded. Your ticket details are below."
        payment_message = "Payment/booking confirmation is still pending. This email is a booking receipt, not final confirmation."
    html = f"""<!doctype html><html><body style="margin:0;background:#101010;font-family:Arial,sans-serif;color:#fff;padding:24px">
    <div style="max-width:600px;margin:auto;background:#1b1b1b;border:1px solid #333;border-radius:14px;overflow:hidden">
    <div style="background:#e50914;padding:22px 26px;font-size:25px;font-weight:bold">CINEBOOK</div>
    <div style="padding:26px"><h2 style="margin-top:0">{heading}</h2>
    <p style="color:#ccc">{status_message}</p>
    <table style="width:100%;border-collapse:collapse">{details}</table>
    <p style="margin-top:22px;color:#ffcf70">{payment_message}</p>
    <p style="color:#aaa;font-size:13px">Your QR code and PDF ticket are attached.</p>
    <p style="color:#aaa">Thank you,<br>CINEBOOK Team</p></div></div></body></html>"""
    plain = strip_tags(html)
    try:
        email = EmailMultiAlternatives(
            subject, plain, settings.DEFAULT_FROM_EMAIL, [recipient]
        )
        email.attach_alternative(html, "text/html")
        if booking.qr_code:
            with booking.qr_code.open("rb") as qr_file:
                email.attach(f"CINEBOOK_{booking.booking_id}.png", qr_file.read(), "image/png")
        if booking.pdf_ticket:
            with booking.pdf_ticket.open("rb") as ticket_file:
                email.attach(f"CINEBOOK_Ticket_{booking.booking_id}.pdf", ticket_file.read(), "application/pdf")
        sent = email.send(fail_silently=False)
        booking.email_status = "sent" if sent else "failed"
        if sent:
            booking.email_sent_at = now()
        else:
            booking.last_email_error = "Email backend returned zero sent messages."
        booking.save(update_fields=["email_attempts", "last_email_attempt", "email_status", "email_sent_at", "last_email_error", "updated_at"])
        return bool(sent)
    except Exception as exc:
        logger.exception("Booking email failed for %s", booking.booking_id)
        booking.email_status = "failed"
        booking.last_email_error = str(exc)[:2000]
        booking.save(update_fields=["email_attempts", "last_email_attempt", "email_status", "last_email_error", "updated_at"])
        return False


logger = logging.getLogger(__name__)


@require_POST
def retry_booking_email(request, booking_id):
    booking = get_object_or_404(Booking, booking_id=booking_id)
    if not _booking_visible_to_request(request, booking) or booking.status != "confirmed":
        raise Http404("Booking not found.")
    if booking.email_status == "sent":
        messages.info(request, "The booking email has already been sent.")
    elif booking.email_attempts >= 3:
        messages.error(request, "Email retry limit reached. Please contact support.")
    else:
        if send_booking_confirmation_email(booking):
            messages.success(request, "Booking email sent successfully.")
        else:
            messages.error(request, "Email could not be sent. Please try again later.")
    return redirect("booking_success", booking_id=booking.booking_id)



def download_booking_ticket(request, booking_id):
    booking = get_object_or_404(Booking, booking_id=booking_id)

    if not _booking_visible_to_request(request, booking) or booking.status != "confirmed":
        raise Http404("Booking not found.")

    # Regenerate legacy local PDFs into Cloudinary storage.
    if (
        not booking.pdf_ticket
        or not str(booking.pdf_ticket.name).startswith("raw:")
    ):
        generate_pdf_ticket(booking)
        booking.refresh_from_db()

    if not booking.pdf_ticket:
        raise Http404("Ticket PDF is not available.")

    try:
        return FileResponse(
            booking.pdf_ticket.open("rb"),
            as_attachment=True,
            filename=f"CINEBOOK_{booking.booking_id}.pdf",
            content_type="application/pdf",
        )
    except Exception:
        logger.exception(
            "PDF download failed for booking %s",
            booking.booking_id,
        )
        raise



def _complete_paid_booking_artifacts(booking, request=None):
    """Create ticket artifacts and send confirmation only after verified capture."""
    booking.refresh_from_db()
    if booking.status != "confirmed" or not booking.paid_transaction_id:
        return
    if not booking.qr_code:
        generate_booking_qr(booking, request)
    if not booking.pdf_ticket:
        generate_pdf_ticket(booking)
    booking.refresh_from_db()
    if booking.email_status == "pending" and booking.email_attempts == 0:
        send_booking_confirmation_email(booking)


def _booking_visible_to_request(request, booking):
    # UUID links act as bearer links for guest bookings; account bookings are owner-only.
    if booking.user_id:
        return request.user.is_authenticated and booking.user_id == request.user.id
    return True


def _release_booking_without_attempt(booking_id):
    showtime_id = Booking.objects.values_list("showtime_id", flat=True).get(pk=booking_id)
    with transaction.atomic():
        ShowTime.objects.select_for_update().get(pk=showtime_id)
        booking = Booking.objects.select_for_update().get(pk=booking_id)
        if booking.status != "confirmed" and not booking.seats_released:
            release_booking_seats_locked(booking, target_status="cancelled")


def _seat_owner_token(request):
    """Session-bound opaque identity for temporary guest/account seat holds."""
    return get_session_key(request)


@require_http_methods(["GET"])
def seat_availability(request, showtime_id):
    showtime = get_object_or_404(ShowTime, pk=showtime_id)
    try:
        expire_showtime_holds(showtime.pk)
    except OperationalError:
        return JsonResponse({"ok": False, "message": "Seat availability is busy right now. Refresh in a moment."}, status=503)
    owner_token = _seat_owner_token(request)
    active = SeatReservation.objects.filter(showtime=showtime, status__in=["reserved", "booked"])
    state = {row.seat_label: row for row in active}
    now = timezone.now()
    seats = []
    for row in SEAT_ROWS:
        for number in range(1, SEATS_PER_ROW + 1):
            label = f"{row}{number}"
            reservation = state.get(label)
            if reservation is None:
                status, own, expiry = "available", False, None
            elif reservation.status == "booked":
                status, own, expiry = "booked", False, None
            elif reservation.owner_token == owner_token and reservation.booking_id is None:
                status, own, expiry = "reserved", True, reservation.reserved_until.isoformat() if reservation.reserved_until else None
            else:
                status, own, expiry = "reserved", False, reservation.reserved_until.isoformat() if reservation.reserved_until else None
            seats.append({"label": label, "status": status, "mine": own, "reserved_until": expiry})
    return JsonResponse({"showtime_id": showtime.pk, "seats": seats, "hold_seconds": HOLD_SECONDS})


@require_POST
def reserve_seat_selection(request, showtime_id):
    showtime = get_object_or_404(ShowTime, pk=showtime_id)
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"ok": False, "message": "Invalid seat selection data."}, status=400)
    seats = payload.get("seats")
    ok, message, expires = reserve_seats(showtime.pk, _seat_owner_token(request), seats)
    if not ok:
        return JsonResponse({"ok": False, "message": message}, status=409)
    return JsonResponse({"ok": True, "message": message, "expires_at": expires.isoformat(), "hold_seconds": HOLD_SECONDS})


@require_POST
def release_seat_selection(request, showtime_id):
    showtime = get_object_or_404(ShowTime, pk=showtime_id)
    try:
        count = release_owner_holds(showtime.pk, _seat_owner_token(request))
    except OperationalError:
        return JsonResponse({"ok": False, "message": "Seat release is temporarily busy. The 20-minute hold will expire automatically."}, status=503)
    return JsonResponse({"ok": True, "released": count})


def create_booking(request, movie_id):
    movie = get_object_or_404(Movie, id=movie_id)
    owner_token = _seat_owner_token(request)
    if request.method == "POST":
        form = BookingForm(request.POST, movie=movie, owner_token=owner_token)
        if form.is_valid():
            if not razorpay_is_configured():
                form.add_error(None, "Online payment is not configured yet. Add Razorpay Test Mode API keys to your environment and restart the server.")
            else:
                requested_showtime = form.cleaned_data["showtime"]
                try:
                    submitted_seats = json.loads(form.cleaned_data["selected_seats"])
                except (json.JSONDecodeError, TypeError):
                    submitted_seats = None
                seat_labels = valid_seat_labels(submitted_seats)
                if seat_labels is None:
                    form.add_error("selected_seats", "Please select 1–10 seats from the seat map.")
                elif len(seat_labels) != len(submitted_seats):
                    form.add_error("selected_seats", "Seat selection contains invalid or duplicate values.")
                elif len(seat_labels) != form.cleaned_data["total_tickets"]:
                    form.add_error("total_tickets", "Ticket count must match the selected seats.")
                else:
                    owner_token = _seat_owner_token(request)
                    booking = None
                    try:
                        with transaction.atomic():
                            showtime = ShowTime.objects.select_for_update().get(pk=requested_showtime.pk)
                            local_today = timezone.localdate()
                            local_now = timezone.localtime().time().replace(tzinfo=None)
                            if showtime.show_date < local_today or (showtime.show_date == local_today and showtime.show_time <= local_now):
                                form.add_error("showtime", "This show has already started. Please select an upcoming show.")
                                raise ValueError("showtime_started")
                            held_rows = list(SeatReservation.objects.select_for_update().filter(
                                showtime=showtime, owner_token=owner_token, status="reserved", booking__isnull=True,
                                seat_label__in=seat_labels, reserved_until__gt=timezone.now(),
                            ))
                            if {r.seat_label for r in held_rows} != set(seat_labels):
                                form.add_error("selected_seats", "Your seat hold expired or changed. Please refresh the seat map and select again.")
                                raise ValueError("seat_hold_missing")
                            booking = Booking.objects.create(
                                user=request.user if request.user.is_authenticated else None,
                                guest_name=form.cleaned_data["guest_name"],
                                guest_email=form.cleaned_data["guest_email"],
                                showtime=showtime,
                                seat_numbers=seat_labels,
                                total_tickets=len(seat_labels),
                                total_amount=showtime.ticket_price * len(seat_labels),
                                status="pending",
                                seats_released=False,
                            )
                            SeatReservation.objects.filter(pk__in=[r.pk for r in held_rows]).update(
                                booking=booking, owner_token="",
                                reserved_until=timezone.now() + timedelta(seconds=HOLD_SECONDS),
                                updated_at=timezone.now()
                            )
                    except ValueError:
                        booking = None
                    except OperationalError as exc:
                        # SQLite can briefly be busy when another request or the
                        # maintenance worker writes at the same time. Never expose
                        # the debug traceback to the customer for this transient case.
                        if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                            form.add_error(None, "The booking database is temporarily busy. Your seat hold may still be active; please wait a moment and retry.")
                            booking = None
                        else:
                            raise
                    if booking is not None:
                        try:
                            payment = create_payment_attempt(booking)
                            return redirect("payment_checkout", booking_id=booking.booking_id, payment_id=payment.pk)
                        except PaymentGatewayError as exc:
                            _release_booking_without_attempt(booking.pk)
                            messages.error(request, str(exc))
                            return redirect("booking_success", booking_id=booking.booking_id)
    else:
        form = BookingForm(movie=movie, owner_token=owner_token, initial={"selected_seats": ""})
    return render(request, "booking_form.html", {"movie": movie, "form": form})


@require_POST
def change_booking_seats(request, booking_id):
    booking = get_object_or_404(Booking, booking_id=booking_id)
    if not _booking_visible_to_request(request, booking):
        raise Http404("Booking not found.")
    with transaction.atomic():
        ShowTime.objects.select_for_update().get(pk=booking.showtime_id)
        active = list(PaymentTransaction.objects.select_for_update().filter(
            booking=booking, status__in=["created", "authorized"]
        ).order_by("pk"))
        locked = Booking.objects.select_for_update().get(pk=booking.pk)
        if locked.status != "pending" or locked.paid_transaction_id or locked.seats_released:
            messages.error(request, "Seats cannot be changed after payment or confirmation.")
            return redirect("booking_success", booking_id=locked.booking_id)
        if any(payment.status == "authorized" for payment in active):
            messages.warning(request, "A payment is authorised. Wait for its final status before changing seats.")
            return redirect("booking_success", booking_id=locked.booking_id)
        for payment in active:
            payment.status = "cancelled"
            payment.failure_release_at = None
            payment.error_description = "Customer returned to change seat selection."
            payment.save(update_fields=["status", "failure_release_at", "error_description", "updated_at"])
        release_booking_seats_locked(locked, target_status="cancelled")
    messages.info(request, "Your previous seat hold was released. Please select seats again.")
    return redirect("create_booking", movie_id=booking.showtime.movie_id)


@require_http_methods(["GET"])
def payment_checkout(request, booking_id, payment_id):
    booking = get_object_or_404(Booking.objects.select_related("showtime__movie", "showtime__theater"), booking_id=booking_id)
    if not _booking_visible_to_request(request, booking):
        raise Http404("Booking not found.")
    payment = get_object_or_404(PaymentTransaction, pk=payment_id, booking=booking)
    if booking.status == "confirmed":
        return redirect("booking_success", booking_id=booking.booking_id)
    if payment.status != "created" or payment.expires_at <= timezone.now() or booking.seats_released:
        if payment.status == "created" and payment.expires_at <= timezone.now():
            mark_attempt_failed(payment, status="expired", error_description="Payment window expired.")
        messages.warning(request, "This payment session is no longer active. Please retry payment.")
        return redirect("booking_success", booking_id=booking.booking_id)
    if not razorpay_is_configured():
        messages.error(request, "Razorpay Test Mode keys are not configured.")
        return redirect("booking_success", booking_id=booking.booking_id)
    return render(request, "payment_checkout.html", {
        "booking": booking,
        "payment": payment,
        "razorpay_key_id": settings.RAZORPAY_KEY_ID,
        "amount_paise": amount_to_paise(payment.amount),
        "currency": payment.currency,
        "payment_expires_at_ms": int(payment.expires_at.timestamp() * 1000),
        "change_seats_url": reverse("change_booking_seats", kwargs={"booking_id": booking.booking_id}),
        "success_url": reverse("payment_success", kwargs={"booking_id": booking.booking_id}),
        "failed_url": reverse("payment_failed", kwargs={"booking_id": booking.booking_id}),
        "cancel_url": reverse("payment_cancelled", kwargs={"booking_id": booking.booking_id}),
    })


@require_POST
def payment_success(request, booking_id):
    booking = get_object_or_404(Booking, booking_id=booking_id)
    if not _booking_visible_to_request(request, booking):
        raise Http404("Booking not found.")
    try:
        data = json.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"ok": False, "message": "Invalid payment response."}, status=400)
    order_id = str(data.get("razorpay_order_id") or "")
    payment_id = str(data.get("razorpay_payment_id") or "")
    signature = str(data.get("razorpay_signature") or "")
    payment = get_object_or_404(PaymentTransaction, booking=booking, razorpay_order_id=order_id)
    if not verify_checkout_signature(payment.razorpay_order_id, payment_id, signature):
        return JsonResponse({"ok": False, "message": "Payment signature verification failed."}, status=400)
    try:
        entity = razorpay_api_request("GET", f"/payments/{payment_id}")
        if entity.get("order_id") != payment.razorpay_order_id:
            raise PaymentGatewayError("Payment does not belong to this booking order.")
        if entity.get("status") == "authorized":
            mark_attempt_authorized(payment, entity)
            entity = capture_authorized_payment(payment, entity)
        if entity.get("status") == "authorized":
            mark_attempt_authorized(payment, entity)
            return JsonResponse({"ok": False, "pending": True, "message": "Payment is authorised and awaiting final capture confirmation. Do not pay again; refresh the booking status shortly.", "redirect": reverse("booking_success", kwargs={"booking_id": booking.booking_id})}, status=202)
        if entity.get("status") != "captured":
            if entity.get("status") == "failed":
                mark_attempt_failed(payment, status="failed", error_code=entity.get("error_code", ""), error_description=entity.get("error_description", ""), raw_response=entity)
            return JsonResponse({"ok": False, "message": "Razorpay has not confirmed a captured payment yet."}, status=400)
        result = mark_attempt_captured(payment, entity)
        booking.refresh_from_db()
        if result == "confirmed_now":
            _complete_paid_booking_artifacts(booking, request)
        if result in {"duplicate_payment", "late_payment_refund_required"}:
            return JsonResponse({"ok": False, "message": "Payment received, but the booking could not be applied to this reservation. Please contact support for a refund.", "redirect": reverse("booking_success", kwargs={"booking_id": booking.booking_id})}, status=409)
        return JsonResponse({"ok": True, "message": "Payment verified. Your booking is confirmed.", "redirect": reverse("booking_success", kwargs={"booking_id": booking.booking_id})})
    except PaymentGatewayError as exc:
        return JsonResponse({"ok": False, "message": str(exc)}, status=502)


@require_POST
def payment_failed(request, booking_id):
    booking = get_object_or_404(Booking, booking_id=booking_id)
    if not _booking_visible_to_request(request, booking):
        raise Http404("Booking not found.")
    try:
        data = json.loads(request.body.decode("utf-8") or "{}")
        payment_id = str(data.get("razorpay_payment_id") or "")
        payment = get_object_or_404(PaymentTransaction, booking=booking, razorpay_order_id=str(data.get("razorpay_order_id") or ""))
        entity = razorpay_api_request("GET", f"/payments/{payment_id}")
        if (
            entity.get("order_id") != payment.razorpay_order_id
            or entity.get("status") != "failed"
            or int(entity.get("amount", -1)) != amount_to_paise(payment.amount)
            or entity.get("currency") != payment.currency
        ):
            return JsonResponse({"ok": False, "message": "Razorpay has not verified this transaction as failed."}, status=400)
        mark_attempt_failed(payment, status="failed", error_code=entity.get("error_code", ""), error_description=entity.get("error_description", ""), raw_response=entity)
        return JsonResponse({"ok": True, "redirect": reverse("booking_success", kwargs={"booking_id": booking.booking_id})})
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"ok": False, "message": "Invalid payment failure response."}, status=400)
    except PaymentGatewayError as exc:
        return JsonResponse({"ok": False, "message": str(exc)}, status=502)


@require_POST
def payment_cancelled(request, booking_id):
    booking = get_object_or_404(Booking, booking_id=booking_id)
    if not _booking_visible_to_request(request, booking):
        raise Http404("Booking not found.")
    try:
        data = json.loads(request.body.decode("utf-8") or "{}")
        payment = get_object_or_404(PaymentTransaction, booking=booking, pk=data.get("payment_transaction_id"))
        # A successful charge can race with a modal close; check Razorpay before releasing seats.
        captured = get_captured_payment_for_order(payment.razorpay_order_id)
        if captured:
            result = mark_attempt_captured(payment, captured)
            booking.refresh_from_db()
            if result == "confirmed_now":
                _complete_paid_booking_artifacts(booking, request)
        else:
            # Dismissing Razorpay Checkout does not prove an asynchronous UPI/QR
            # payment failed. Keep the order and seat hold active until the
            # payment window expires and the maintenance worker reconciles it.
            return JsonResponse({
                "ok": True,
                "pending": True,
                "message": "Checkout closed. Payment may still be processing; do not pay again. Your seats remain held until the payment window expires.",
                "redirect": reverse("booking_success", kwargs={"booking_id": booking.booking_id}),
            })
        return JsonResponse({"ok": True, "redirect": reverse("booking_success", kwargs={"booking_id": booking.booking_id})})
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"ok": False, "message": "Invalid cancellation request."}, status=400)
    except PaymentGatewayError as exc:
        # Fail closed: do not release seats while Razorpay status cannot be checked.
        return JsonResponse({"ok": False, "message": str(exc)}, status=502)


@csrf_exempt
@require_POST
def razorpay_webhook(request):
    signature = request.headers.get("X-Razorpay-Signature", "")
    event_id = request.headers.get("X-Razorpay-Event-Id", "")
    raw_body = request.body
    if not verify_webhook_signature(raw_body, signature):
        return JsonResponse({"ok": False, "message": "Invalid webhook signature."}, status=400)
    if not event_id:
        return JsonResponse({"ok": False, "message": "Missing Razorpay event id."}, status=400)
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"ok": False, "message": "Invalid webhook JSON."}, status=400)
    event_type = str(payload.get("event") or "")
    # Store an audit copy without customer contact data or card/UPI details.
    stored_payload = copy.deepcopy(payload)
    for entity_group in stored_payload.get("payload", {}).values():
        if isinstance(entity_group, dict) and isinstance(entity_group.get("entity"), dict):
            for private_key in ("email", "contact", "card", "vpa", "wallet", "customer_id", "token_id"):
                entity_group["entity"].pop(private_key, None)
    try:
        with transaction.atomic():
            event, created = PaymentWebhookEvent.objects.get_or_create(
                event_id=event_id,
                defaults={"event_type": event_type, "payload": stored_payload},
            )
            if not created and event.processed:
                return JsonResponse({"ok": True, "duplicate": True})
            payment_entity = payload.get("payload", {}).get("payment", {}).get("entity", {})
            if event_type == "payment.authorized":
                payment = locate_transaction_for_order(str(payment_entity.get("order_id") or ""))
                if payment and payment_entity.get("status") == "authorized":
                    mark_attempt_authorized(payment, payment_entity)
            elif event_type == "payment.captured":
                payment = locate_transaction_for_order(str(payment_entity.get("order_id") or ""))
                if payment:
                    result = mark_attempt_captured(payment, payment_entity)
                    # Keep the webhook endpoint fast; ticket/email creation runs on the
                    # checkout return page or the finalize_paid_bookings command.
            elif event_type == "order.paid":
                order_entity = payload.get("payload", {}).get("order", {}).get("entity", {})
                order_id = str(order_entity.get("id") or "")
                payment_entity = payload.get("payload", {}).get("payment", {}).get("entity", {})
                payment = locate_transaction_for_order(order_id)
                # Razorpay's order.paid event includes both order and payment entities.
                # Use the signed event snapshot directly to keep webhook handling fast.
                if payment:
                    if payment_entity.get("status") != "captured":
                        raise PaymentGatewayError("order.paid webhook did not include a captured payment entity.")
                    mark_attempt_captured(payment, payment_entity)
                    # Keep the webhook endpoint fast; ticket/email creation runs on the
                    # checkout return page or the finalize_paid_bookings command.
            elif event_type == "payment.failed":
                payment = locate_transaction_for_order(str(payment_entity.get("order_id") or ""))
                if payment and payment_entity.get("status") == "failed":
                    mark_attempt_failed(
                        payment,
                        status="failed",
                        error_code=payment_entity.get("error_code", ""),
                        error_description=payment_entity.get("error_description", ""),
                        raw_response=payment_entity,
                    )
            event.processed = True
            event.processed_at = timezone.now()
            event.save(update_fields=["processed", "processed_at"])
    except IntegrityError:
        return JsonResponse({"ok": True, "duplicate": True})
    except PaymentGatewayError as exc:
        # Leave the event unprocessed so Razorpay can retry delivery.
        PaymentWebhookEvent.objects.filter(event_id=event_id).update(processing_error=str(exc)[:2000])
        return JsonResponse({"ok": False, "message": str(exc)}, status=503)
    return JsonResponse({"ok": True})


@require_http_methods(["GET"])
def retry_payment(request, booking_id):
    booking = get_object_or_404(Booking.objects.select_related("showtime__movie", "showtime__theater"), booking_id=booking_id)
    if not _booking_visible_to_request(request, booking):
        raise Http404("Booking not found.")
    if booking.status == "confirmed":
        return redirect("booking_success", booking_id=booking.booking_id)
    if not _showtime_is_upcoming(booking.showtime):
        messages.error(request, "This show has already started or passed. An unpaid booking cannot be retried; please choose an upcoming show.")
        return redirect("booking_success", booking_id=booking.booking_id)
    if not razorpay_is_configured():
        messages.error(request, "Razorpay Test Mode keys are not configured yet.")
        return redirect("booking_success", booking_id=booking.booking_id)

    if booking.seat_numbers:
        active_seats = set(SeatReservation.objects.filter(
            booking=booking, status="reserved", reserved_until__gt=timezone.now()
        ).values_list("seat_label", flat=True))
        if booking.seats_released or active_seats != set(booking.seat_numbers):
            if booking.status == "pending" and not booking.seats_released:
                _release_booking_without_attempt(booking.pk)
            messages.warning(request, "Your seat reservation has expired. Please select seats again before paying.")
            return redirect("create_booking", movie_id=booking.showtime.movie_id)

    latest = booking.payment_transactions.order_by("-created_at").first()
    if latest and latest.status in {"created", "authorized"} and latest.expires_at > timezone.now() and not booking.seats_released:
        if latest.status == "created":
            return redirect("payment_checkout", booking_id=booking.booking_id, payment_id=latest.pk)
        # An authorization is not a captured payment. Do not create a second
        # order while the original payment is awaiting capture/expiry.
        return redirect("booking_success", booking_id=booking.booking_id)
    if latest and latest.status == "created":
        mark_attempt_failed(latest, status="expired", error_description="Payment window expired before retry.")
        booking.refresh_from_db()

    with transaction.atomic():
        showtime = ShowTime.objects.select_for_update().get(pk=booking.showtime_id)
        locked_booking = Booking.objects.select_for_update().get(pk=booking.pk)
        if locked_booking.seats_released or locked_booking.status == "cancelled":
            if showtime.available_seats < locked_booking.total_tickets:
                messages.error(request, "Sorry, these seats are no longer available. Please create a new booking.")
                return redirect("booking_success", booking_id=booking.booking_id)
            ShowTime.objects.filter(pk=showtime.pk).update(available_seats=F("available_seats") - locked_booking.total_tickets)
            locked_booking.seats_released = False
            locked_booking.status = "pending"
            locked_booking.save(update_fields=["seats_released", "status", "updated_at"])
    try:
        payment = create_payment_attempt(locked_booking)
        return redirect("payment_checkout", booking_id=locked_booking.booking_id, payment_id=payment.pk)
    except PaymentGatewayError as exc:
        _release_booking_without_attempt(locked_booking.pk)
        messages.error(request, str(exc))
        return redirect("booking_success", booking_id=locked_booking.booking_id)


def booking_success(request, booking_id):
    booking = get_object_or_404(Booking.objects.select_related("showtime__movie", "showtime__theater__city", "paid_transaction"), booking_id=booking_id)
    if not _booking_visible_to_request(request, booking):
        raise Http404("Booking not found.")
    if booking.status == "confirmed" and booking.paid_transaction_id:
        _complete_paid_booking_artifacts(booking, request)
        booking.refresh_from_db()
    latest_payment = booking.payment_transactions.order_by("-created_at").first()
    showtime_started = not _showtime_is_upcoming(booking.showtime)
    return render(request, "booking_success.html", {
        "booking": booking,
        "latest_payment": latest_payment,
        "showtime_started": showtime_started,
    })


@login_required
@require_http_methods(["GET"])
def profile(request):
    bookings = Booking.objects.filter(user=request.user).select_related(
        "showtime__movie", "showtime__theater__city", "paid_transaction"
    ).prefetch_related("payment_transactions")
    payments = PaymentTransaction.objects.filter(booking__user=request.user).select_related(
        "booking__showtime__movie", "booking__showtime__theater"
    )
    return render(request, "profile.html", {"bookings": bookings, "payments": payments})



def verify_booking(request, booking_id):
    """Public QR verification endpoint for CINEBOOK tickets."""
    booking = get_object_or_404(
        Booking.objects.select_related(
            "showtime__movie",
            "showtime__theater",
            "paid_transaction",
        ),
        booking_id=booking_id,
    )

    payment = booking.paid_transaction

    verification_status = "invalid"
    verification_message = "This booking is not valid for entry."
    payment_verified = False

    if booking.status == "cancelled":
        verification_status = "invalid"
        verification_message = "This booking has been cancelled."

    elif booking.status == "pending":
        verification_status = "pending"
        verification_message = "Payment has not been confirmed. Entry is not permitted."

    elif booking.status == "confirmed" and payment is None:
        verification_status = "invalid"
        verification_message = "No verified payment is linked to this booking."

    elif booking.status == "confirmed" and payment.status != "captured":
        verification_status = "invalid"
        verification_message = "The linked payment is not captured. Entry is not permitted."

    elif booking.status == "confirmed" and (
        payment.is_duplicate
        or payment.requires_refund
        or payment.refund_status != "none"
    ):
        verification_status = "invalid"
        verification_message = (
            "This payment has a duplicate or refund-related issue. "
            "Please contact CINEBOOK support."
        )

    elif booking.status == "confirmed" and payment.status == "captured":
        verification_status = "valid"
        verification_message = (
            "Payment successfully verified. This booking is confirmed."
        )
        payment_verified = True

    return render(
        request,
        "booking_verification.html",
        {
            "booking": booking,
            "payment": payment,
            "verification_status": verification_status,
            "verification_message": verification_message,
            "payment_verified": payment_verified,
        },
    )



def register(request):
    if request.user.is_authenticated:
        return redirect("home")
    if request.method == "POST":
        form = CinebookRegistrationForm(request.POST)
        if form.is_valid():
            user = form.save()
            auth_login(request, user)
            messages.success(request, "Your CINEBOOK account has been created.")
            return redirect("home")
    else:
        form = CinebookRegistrationForm()
    return render(request, "registration/register.html", {"form": form})
