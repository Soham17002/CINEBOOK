from django.db import migrations, models


TRAILERS = {
    "Interstellar": "https://www.youtube.com/watch?v=zSWdZVtXT7E",
    "Inception": "https://www.youtube.com/watch?v=YoHD9XEInc0",
    "Avatar": "https://www.youtube.com/watch?v=5PSNL1qE6VY",
    "Avengers: Endgame": "https://www.youtube.com/watch?v=TcMBFSGVi1c",
    "The Dark Knight": "https://www.youtube.com/watch?v=EXeTwQWrcwY",
    "3 Idiots": "https://www.youtube.com/watch?v=xvszmNXdM4w",
    "Brahmastra: Part One – Shiva": "https://www.youtube.com/watch?v=sWpm-RsRmWA",
    "Brahmastra: Part One - Shiva": "https://www.youtube.com/watch?v=sWpm-RsRmWA",
    "Jawan": "https://www.youtube.com/watch?v=COv52Qyctws",
}


def seed_movie_trailers(apps, schema_editor):
    Movie = apps.get_model("movies", "Movie")
    for title, url in TRAILERS.items():
        movie = Movie.objects.filter(title__iexact=title, trailer_url="").first()
        if movie:
            movie.trailer_url = url
            movie.save(update_fields=["trailer_url"])


def reverse_seed_movie_trailers(apps, schema_editor):
    Movie = apps.get_model("movies", "Movie")
    for title, url in TRAILERS.items():
        Movie.objects.filter(title__iexact=title, trailer_url=url).update(trailer_url="")


class Migration(migrations.Migration):
    dependencies = [("movies", "0011_seed_3_idiots_media")]

    operations = [
        migrations.AlterField(
            model_name="movie",
            name="poster",
            field=models.URLField(blank=True, max_length=500),
        ),
        migrations.AlterField(
            model_name="movie",
            name="trailer_url",
            field=models.URLField(blank=True, help_text="YouTube video URL only", max_length=500),
        ),
        migrations.AlterField(
            model_name="movieimage",
            name="image_url",
            field=models.URLField(blank=True, help_text="Optional direct image URL. Use either an uploaded image or an image URL.", max_length=500),
        ),
        migrations.RunPython(seed_movie_trailers, reverse_seed_movie_trailers),
    ]
