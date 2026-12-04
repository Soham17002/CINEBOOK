from django.urls import path
from django.contrib.auth import views as auth_views
from . import views

urlpatterns = [
    # Account access
    path("accounts/register/", views.register, name="register"),
    path("accounts/login/", auth_views.LoginView.as_view(template_name="registration/login.html", redirect_authenticated_user=True), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("profile/", views.profile, name="profile"),

    # Task 1: Movie discovery
    path("", views.home, name="home"),
    path("movie-suggestions/", views.movie_suggestions, name="movie_suggestions"),
    path("movie/<int:movie_id>/", views.movie_detail, name="movie_detail"),

    # Task 2: Ticket booking and tickets
    path("movie/<int:movie_id>/book/", views.create_booking, name="create_booking"),
    path("showtime/<int:showtime_id>/seats/", views.seat_availability, name="seat_availability"),
    path("showtime/<int:showtime_id>/seats/reserve/", views.reserve_seat_selection, name="reserve_seat_selection"),
    path("showtime/<int:showtime_id>/seats/release/", views.release_seat_selection, name="release_seat_selection"),
    path("booking/success/<uuid:booking_id>/", views.booking_success, name="booking_success"),
    path("booking/<uuid:booking_id>/change-seats/", views.change_booking_seats, name="change_booking_seats"),
    path("booking/<uuid:booking_id>/retry-email/", views.retry_booking_email, name="retry_booking_email"),
    path("booking/<uuid:booking_id>/ticket/", views.download_booking_ticket, name="download_booking_ticket"),
    path("booking/verify/<uuid:booking_id>/", views.verify_booking, name="verify_booking"),

    # Task 3: Reviews and moderation
    path("reviews/<int:review_id>/edit/", views.edit_review, name="edit_review"),
    path("reviews/<int:review_id>/report/", views.report_review, name="report_review"),

    # Task 4: Razorpay payment flow
    path("booking/<uuid:booking_id>/checkout/<int:payment_id>/", views.payment_checkout, name="payment_checkout"),
    path("booking/<uuid:booking_id>/payment/success/", views.payment_success, name="payment_success"),
    path("booking/<uuid:booking_id>/payment/failed/", views.payment_failed, name="payment_failed"),
    path("booking/<uuid:booking_id>/payment/cancelled/", views.payment_cancelled, name="payment_cancelled"),
    path("booking/<uuid:booking_id>/retry-payment/", views.retry_payment, name="retry_payment"),
    path("payments/razorpay/webhook/", views.razorpay_webhook, name="razorpay_webhook"),
]
