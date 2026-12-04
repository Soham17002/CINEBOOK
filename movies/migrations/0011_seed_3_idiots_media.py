from django.db import migrations


TRAILER_URL = "https://www.youtube.com/watch?v=xvszmNXdM4w"
GALLERY_STILLS = [
    (
        "https://img.youtube.com/vi/xvszmNXdM4w/hqdefault.jpg",
        "Official 3 Idiots trailer still",
        1,
    ),
    (
        "https://img.youtube.com/vi/zrVVdgTurYk/hqdefault.jpg",
        "Official theatrical trailer still",
        2,
    ),
]


def seed_3_idiots_media(apps, schema_editor):
    Movie = apps.get_model("movies", "Movie")
    MovieImage = apps.get_model("movies", "MovieImage")
    movie = Movie.objects.filter(title__iexact="3 idiots").first()
    if not movie:
        return
    if not movie.trailer_url:
        movie.trailer_url = TRAILER_URL
        movie.save(update_fields=["trailer_url"])
    for image_url, caption, order in GALLERY_STILLS:
        MovieImage.objects.get_or_create(
            movie_id=movie.pk,
            image_url=image_url,
            defaults={
                "caption": caption,
                "is_primary": False,
                "order": order,
            },
        )


def reverse_seed_3_idiots_media(apps, schema_editor):
    Movie = apps.get_model("movies", "Movie")
    MovieImage = apps.get_model("movies", "MovieImage")
    MovieImage.objects.filter(
        image_url__in=[item[0] for item in GALLERY_STILLS],
        caption__in=[item[1] for item in GALLERY_STILLS],
    ).delete()
    Movie.objects.filter(
        title__iexact="3 idiots",
        trailer_url=TRAILER_URL,
    ).update(trailer_url="")


class Migration(migrations.Migration):
    dependencies = [("movies", "0010_seed_endgame_trailer")]

    operations = [
        migrations.RunPython(seed_3_idiots_media, reverse_seed_3_idiots_media),
    ]
