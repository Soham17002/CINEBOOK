import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("movies", "0007_booking_email_tracking"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="movie", name="trailer_url",
            field=models.URLField(blank=True, help_text="YouTube video URL only"),
        ),
        migrations.AddField(
            model_name="movie", name="age_certification",
            field=models.CharField(default="UA", max_length=10, choices=[("U", "U - Universal"), ("UA", "UA - Parental Guidance"), ("A", "A - Adults Only"), ("S", "S - Special Category")]),
        ),
        migrations.AlterField(
            model_name="movie", name="rating",
            field=models.DecimalField(decimal_places=1, default=0, help_text="Average viewer rating out of 10; maintained automatically from reviews.", max_digits=3),
        ),
        migrations.AddField(
            model_name="booking", name="attended",
            field=models.BooleanField(default=False, help_text="Mark only after checking the ticket holder attended the show."),
        ),
        migrations.AddField(
            model_name="booking", name="attended_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.CreateModel(
            name="Language",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=60, unique=True)),
                ("code", models.CharField(blank=True, max_length=12)),
            ],
            options={"ordering": ["name"]},
        ),
        migrations.CreateModel(
            name="CastMember",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=150, unique=True)),
                ("biography", models.TextField(blank=True)),
                ("photo_url", models.URLField(blank=True)),
            ],
            options={"ordering": ["name"]},
        ),
        migrations.CreateModel(
            name="MovieCast",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("character_name", models.CharField(blank=True, max_length=150)),
                ("credit_order", models.PositiveSmallIntegerField(default=0)),
                ("cast_member", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="movie_credits", to="movies.castmember")),
                ("movie", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="cast_credits", to="movies.movie")),
            ],
            options={"ordering": ["credit_order", "cast_member__name"]},
        ),
        migrations.AddConstraint(
            model_name="moviecast",
            constraint=models.UniqueConstraint(fields=("movie", "cast_member", "character_name"), name="unique_movie_cast_character"),
        ),
        migrations.CreateModel(
            name="MovieImage",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("image", models.ImageField(upload_to="movie_gallery/%Y/%m/")),
                ("caption", models.CharField(blank=True, max_length=160)),
                ("is_primary", models.BooleanField(default=False)),
                ("order", models.PositiveSmallIntegerField(default=0)),
                ("movie", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="gallery_images", to="movies.movie")),
            ],
            options={"ordering": ["-is_primary", "order", "id"]},
        ),
        migrations.CreateModel(
            name="MovieReview",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("rating", models.PositiveSmallIntegerField(choices=[(i, f"{i}/10") for i in range(1, 11)])),
                ("title", models.CharField(blank=True, max_length=120)),
                ("body", models.TextField(max_length=2000)),
                ("is_hidden", models.BooleanField(default=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("booking", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="review", to="movies.booking")),
                ("movie", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="reviews", to="movies.movie")),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="cinebook_reviews", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.AddConstraint(
            model_name="moviereview",
            constraint=models.UniqueConstraint(fields=("movie", "user"), name="unique_user_movie_review"),
        ),
        migrations.AddIndex(
            model_name="moviereview",
            index=models.Index(fields=["movie", "-created_at"], name="movies_review_movie_date_idx"),
        ),
        migrations.CreateModel(
            name="ReviewReport",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("reason", models.CharField(max_length=12, choices=[("spam", "Spam"), ("abuse", "Abusive or hateful"), ("spoiler", "Unmarked spoiler"), ("other", "Other")])),
                ("details", models.CharField(blank=True, max_length=500)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("is_resolved", models.BooleanField(default=False)),
                ("reporter", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="cinebook_review_reports", to=settings.AUTH_USER_MODEL)),
                ("review", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="reports", to="movies.moviereview")),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.AddConstraint(
            model_name="reviewreport",
            constraint=models.UniqueConstraint(fields=("review", "reporter"), name="unique_review_reporter"),
        ),
    ]
