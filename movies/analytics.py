"""Database-side analytics for the CINEBOOK admin dashboard.

All booking/payment metrics use ORM aggregates and grouped querysets. No raw
100k-booking queryset is materialized in Python; CSV exports stream grouped rows.
"""
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import Count, Sum, F, Q, Value, DecimalField, IntegerField, ExpressionWrapper, Case, When
from django.db.models.functions import Coalesce, TruncDay, TruncWeek, TruncMonth, ExtractHour
from django.utils import timezone

from .models import Booking, PaymentTransaction, ShowTime

MONEY = DecimalField(max_digits=14, decimal_places=2)
ZERO_MONEY = Value(Decimal("0.00"), output_field=MONEY)
ZERO_INT = Value(0, output_field=IntegerField())


def date_bounds(start_date: date, end_date: date):
    """Convert inclusive local dates to index-friendly aware datetime bounds."""
    tz = timezone.get_current_timezone()
    start = timezone.make_aware(datetime.combine(start_date, time.min), tz)
    end_exclusive = timezone.make_aware(datetime.combine(end_date + timedelta(days=1), time.min), tz)
    return start, end_exclusive


def _payment_queryset(start_date, end_date):
    start, end_exclusive = date_bounds(start_date, end_date)
    return PaymentTransaction.objects.filter(
        status="captured",
        captured_at__gte=start,
        captured_at__lt=end_exclusive,
        is_duplicate=False,
        requires_refund=False,
    )


def _revenue_aggregate(start_date, end_date):
    qs = _payment_queryset(start_date, end_date)
    processed_refund = Case(
        When(refund_status="processed", then=F("refund_amount")),
        default=ZERO_MONEY,
        output_field=MONEY,
    )
    net_expression = ExpressionWrapper(F("amount") - processed_refund, output_field=MONEY)
    return qs.aggregate(
        captured=Coalesce(Sum("amount"), ZERO_MONEY, output_field=MONEY),
        refunds=Coalesce(Sum(processed_refund), ZERO_MONEY, output_field=MONEY),
        net=Coalesce(Sum(net_expression), ZERO_MONEY, output_field=MONEY),
        payments=Count("pk"),
    )


def _booking_queryset(start_date, end_date):
    start, end_exclusive = date_bounds(start_date, end_date)
    return Booking.objects.filter(created_at__gte=start, created_at__lt=end_exclusive)


def _bucket_for_range(start_date, end_date, field_name):
    days = (end_date - start_date).days + 1
    if days <= 45:
        return TruncDay(field_name, tzinfo=timezone.get_current_timezone()), "day"
    if days <= 180:
        return TruncWeek(field_name, tzinfo=timezone.get_current_timezone()), "week"
    return TruncMonth(field_name, tzinfo=timezone.get_current_timezone()), "month"


def _label_bucket(value, kind):
    if kind == "day":
        return timezone.localtime(value).strftime("%b %d, %Y")
    if kind == "week":
        return f"Week of {timezone.localtime(value).strftime('%b %d, %Y')}"
    return timezone.localtime(value).strftime("%b %Y")


def _trend_rows(queryset, key, kind):
    rows = list(queryset)
    peak = max((int(row.get(key) or 0) for row in rows), default=0)
    for row in rows:
        row["label"] = _label_bucket(row["bucket"], kind)
        row["bar_pct"] = round((int(row.get(key) or 0) / peak) * 100, 1) if peak else 0
    return rows


def build_dashboard_data(start_date, end_date):
    """Return compact aggregated data for the dashboard; never raw booking rows."""
    today = timezone.localdate()
    week_start = today - timedelta(days=today.weekday())
    month_start = today.replace(day=1)
    year_start = today.replace(month=1, day=1)
    revenue_periods = {
        "today": (today, today),
        "week": (week_start, today),
        "month": (month_start, today),
        "year": (year_start, today),
        "selected": (start_date, end_date),
    }
    revenue = {key: _revenue_aggregate(*bounds) for key, bounds in revenue_periods.items()}

    booking_qs = _booking_queryset(start_date, end_date)
    booking_summary = booking_qs.aggregate(
        total=Count("pk"),
        confirmed=Count("pk", filter=Q(status="confirmed")),
        cancelled=Count("pk", filter=Q(status="cancelled")),
        pending=Count("pk", filter=Q(status="pending")),
        tickets=Coalesce(Sum("total_tickets", filter=Q(status="confirmed")), ZERO_INT, output_field=IntegerField()),
        cancelled_amount=Coalesce(Sum("total_amount", filter=Q(status="cancelled")), ZERO_MONEY, output_field=MONEY),
    )

    booking_bucket, bucket_kind = _bucket_for_range(start_date, end_date, "created_at")
    booking_trend_qs = booking_qs.annotate(bucket=booking_bucket).values("bucket").annotate(
        bookings=Count("pk"),
        confirmed=Count("pk", filter=Q(status="confirmed")),
        cancelled=Count("pk", filter=Q(status="cancelled")),
        tickets=Coalesce(Sum("total_tickets", filter=Q(status="confirmed")), ZERO_INT, output_field=IntegerField()),
    ).order_by("bucket")
    booking_trend = _trend_rows(booking_trend_qs, "bookings", bucket_kind)

    # The Task 5 seat map is a fixed 10 x 10 layout (100 seats per showtime).
    # Use this canonical capacity rather than inferring capacity from the mutable
    # available_seats counter, which decreases during temporary holds.
    showtimes = ShowTime.objects.filter(show_date__gte=start_date, show_date__lte=end_date)
    theater_capacity = showtimes.values(
        "theater_id", "theater__name", "theater__city__name",
        "theater__city__state", "theater__address",
    ).annotate(shows=Count("pk")).order_by(
        "theater__city__name", "theater__name", "theater_id"
    )
    confirmed_by_theater = Booking.objects.filter(
        status="confirmed", showtime__show_date__gte=start_date, showtime__show_date__lte=end_date
    ).values("showtime__theater_id").annotate(
        booked=Coalesce(Sum("total_tickets"), ZERO_INT, output_field=IntegerField())
    )
    booked_map = {row["showtime__theater_id"]: int(row["booked"] or 0) for row in confirmed_by_theater}
    occupancy = []
    for row in theater_capacity:
        booked = booked_map.get(row["theater_id"], 0)
        capacity = int(row["shows"] or 0) * 100
        occupancy.append({
            "theater": row["theater__name"],
            "city": row["theater__city__name"],
            "state": row["theater__city__state"],
            "address": row["theater__address"],
            "label": f"{row['theater__name']} — {row['theater__city__name']}, {row['theater__city__state']}",
            "shows": row["shows"],
            "booked": booked, "capacity": capacity,
            "occupancy_pct": round(booked * 100 / capacity, 2) if capacity else 0,
            "occupancy_bar_pct": min(round(booked * 100 / capacity, 2), 100) if capacity else 0,
        })
    occupancy.sort(key=lambda row: row["occupancy_pct"], reverse=True)

    confirmed_bookings = booking_qs.filter(status="confirmed")
    top_movies = list(confirmed_bookings.values("showtime__movie__title").annotate(
        bookings=Count("pk"), tickets=Coalesce(Sum("total_tickets"), ZERO_INT, output_field=IntegerField()),
        revenue=Coalesce(Sum("total_amount"), ZERO_MONEY, output_field=MONEY),
    ).order_by("-tickets", "-bookings")[:10])
    top_theaters = list(confirmed_bookings.values(
        "showtime__theater_id", "showtime__theater__name",
        "showtime__theater__city__name", "showtime__theater__city__state",
    ).annotate(
        bookings=Count("pk"), tickets=Coalesce(Sum("total_tickets"), ZERO_INT, output_field=IntegerField()),
        revenue=Coalesce(Sum("total_amount"), ZERO_MONEY, output_field=MONEY),
    ).order_by("-revenue", "-bookings")[:10])
    for row in top_theaters:
        row["label"] = (
            f"{row['showtime__theater__name']} — "
            f"{row['showtime__theater__city__name']}, {row['showtime__theater__city__state']}"
        )

    peak_hours = list(booking_qs.annotate(hour=ExtractHour("created_at", tzinfo=timezone.get_current_timezone())).values("hour").annotate(
        bookings=Count("pk"), tickets=Coalesce(Sum("total_tickets"), ZERO_INT, output_field=IntegerField()),
    ).order_by("-bookings")[:24])
    for row in peak_hours:
        row["hour_label"] = f"{int(row['hour']):02d}:00–{(int(row['hour']) + 1) % 24:02d}:00"

    payment_start, payment_end = date_bounds(start_date, end_date)
    # Processed refunds are attributed to their actual refund timestamp. Pending
    # and failed items use the captured payment date so they remain index-backed
    # and visible in the payment period while awaiting a verified refund event.
    processed_refunds = PaymentTransaction.objects.filter(
        refund_status="processed", refunded_at__gte=payment_start, refunded_at__lt=payment_end
    )
    pending_refunds = PaymentTransaction.objects.filter(
        refund_status="pending", captured_at__gte=payment_start, captured_at__lt=payment_end
    )
    failed_refunds = PaymentTransaction.objects.filter(
        refund_status="failed", captured_at__gte=payment_start, captured_at__lt=payment_end
    )
    review_payments = PaymentTransaction.objects.filter(
        requires_refund=True, captured_at__gte=payment_start, captured_at__lt=payment_end
    )
    refund_summary = {
        "processed_count": processed_refunds.count(),
        "processed_amount": processed_refunds.aggregate(value=Coalesce(Sum("refund_amount"), ZERO_MONEY, output_field=MONEY))["value"],
        "pending_count": pending_refunds.count(),
        "pending_amount": pending_refunds.aggregate(value=Coalesce(Sum("refund_amount"), ZERO_MONEY, output_field=MONEY))["value"],
        "failed_count": failed_refunds.count(),
        "review_count": review_payments.count(),
        "review_amount": review_payments.aggregate(value=Coalesce(Sum("amount"), ZERO_MONEY, output_field=MONEY))["value"],
    }

    User = get_user_model()
    user_start, user_end = date_bounds(start_date, end_date)
    user_bucket, user_bucket_kind = _bucket_for_range(start_date, end_date, "date_joined")
    user_trend_qs = User.objects.filter(date_joined__gte=user_start, date_joined__lt=user_end).annotate(
        bucket=user_bucket
    ).values("bucket").annotate(users=Count("pk")).order_by("bucket")
    user_growth = _trend_rows(user_trend_qs, "users", user_bucket_kind)
    user_summary = User.objects.filter(date_joined__gte=user_start, date_joined__lt=user_end).aggregate(new_users=Count("pk"))

    return {
        "revenue": revenue,
        "booking_summary": booking_summary,
        "cancellation_rate_pct": round(
            (int(booking_summary["cancelled"] or 0) * 100 / int(booking_summary["total"]))
            if booking_summary["total"] else 0, 2
        ),
        "booking_trend": booking_trend,
        "occupancy": occupancy,
        "top_movies": top_movies,
        "top_theaters": top_theaters,
        "peak_hours": peak_hours,
        "refund_summary": refund_summary,
        "user_growth": user_growth,
        "user_summary": user_summary,
        "bucket_kind": bucket_kind,
    }


def iter_csv_rows(start_date, end_date, data):
    """Yield report rows in small chunks for a streaming CSV response."""
    from django.utils.formats import date_format
    yield ["Report", "Period", "Label", "Metric", "Value"]
    for period, stats in data["revenue"].items():
        yield ["Revenue", period, "All eligible captured payments", "Captured", stats["captured"]]
        yield ["Revenue", period, "All eligible captured payments", "Refunded", stats["refunds"]]
        yield ["Revenue", period, "All eligible captured payments", "Net revenue", stats["net"]]
        yield ["Revenue", period, "All eligible captured payments", "Payment count", stats["payments"]]
    for key, value in data["booking_summary"].items():
        yield ["Bookings", "Selected range", "All bookings", key, value]
    yield ["Bookings", "Selected range", "All bookings", "cancellation_rate_percent", data["cancellation_rate_pct"]]
    for row in data["booking_trend"]:
        yield ["Booking trend", row["label"], "All movies", "Bookings", row["bookings"]]
        yield ["Booking trend", row["label"], "All movies", "Confirmed bookings", row["confirmed"]]
        yield ["Booking trend", row["label"], "All movies", "Cancelled bookings", row["cancelled"]]
        yield ["Booking trend", row["label"], "All movies", "Confirmed tickets", row["tickets"]]
    for row in data["occupancy"]:
        yield ["Occupancy", "Selected show dates", row["label"], "Occupancy percent", row["occupancy_pct"]]
        yield ["Occupancy", "Selected show dates", row["label"], "Booked / capacity", f"{row['booked']} / {row['capacity']}"]
    for row in data["top_movies"]:
        yield ["Top movies", "Selected range", row["showtime__movie__title"], "Tickets", row["tickets"]]
        yield ["Top movies", "Selected range", row["showtime__movie__title"], "Revenue", row["revenue"]]
    for row in data["top_theaters"]:
        yield ["Top theaters", "Selected range", row["label"], "Revenue", row["revenue"]]
        yield ["Top theaters", "Selected range", row["label"], "Bookings", row["bookings"]]
    for row in data["peak_hours"]:
        yield ["Peak booking hours", "Selected range", row["hour_label"], "Bookings", row["bookings"]]
    for key, value in data["refund_summary"].items():
        yield ["Refunds", "Selected range", "Payment transactions", key, value]
    for row in data["user_growth"]:
        yield ["User growth", row["label"], "New users", "Users", row["users"]]
