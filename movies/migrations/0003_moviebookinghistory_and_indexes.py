from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("movies", "0002_city_movieview_theater_showtime"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="MovieBookingHistory",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("session_key", models.CharField(blank=True, max_length=40, null=True)),
                ("tickets", models.PositiveSmallIntegerField(default=1)),
                ("status", models.CharField(choices=[("confirmed", "Confirmed"), ("cancelled", "Cancelled")], default="confirmed", max_length=12)),
                ("booked_at", models.DateTimeField(auto_now_add=True)),
                ("movie", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="booking_history", to="movies.movie")),
                ("user", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-booked_at"], "verbose_name_plural": "movie booking histories"},
        ),
        migrations.AddIndex(model_name="moviebookinghistory", index=models.Index(fields=["user", "-booked_at"], name="movies_mbh_user_booked_idx")),
        migrations.AddIndex(model_name="moviebookinghistory", index=models.Index(fields=["session_key", "-booked_at"], name="movies_mbh_session_booked_idx")),
        migrations.AddIndex(model_name="showtime", index=models.Index(fields=["show_date", "show_time"], name="movies_show_date_time_idx")),
        migrations.AddIndex(model_name="showtime", index=models.Index(fields=["theater", "show_date"], name="movies_show_theater_date_idx")),
        migrations.AddIndex(model_name="showtime", index=models.Index(fields=["movie", "ticket_price"], name="movies_show_movie_price_idx")),
        migrations.AddIndex(model_name="movieview", index=models.Index(fields=["user", "-viewed_at"], name="movies_view_user_viewed_idx")),
        migrations.AddIndex(model_name="movieview", index=models.Index(fields=["session_key", "-viewed_at"], name="movies_view_session_viewed_idx")),
    ]
