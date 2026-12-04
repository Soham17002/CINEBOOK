from django.db import migrations


def add_known_trailer(apps, schema_editor):
    Movie = apps.get_model("movies", "Movie")
    Movie.objects.filter(title__iexact="Avengers: Endgame", trailer_url="").update(
        trailer_url="https://www.youtube.com/watch?v=TcMBFSGVi1c"
    )


def reverse_known_trailer(apps, schema_editor):
    Movie = apps.get_model("movies", "Movie")
    Movie.objects.filter(
        title__iexact="Avengers: Endgame",
        trailer_url="https://www.youtube.com/watch?v=TcMBFSGVi1c",
    ).update(trailer_url="")


class Migration(migrations.Migration):
    dependencies = [("movies", "0009_movieimage_image_url")]
    operations = [migrations.RunPython(add_known_trailer, reverse_known_trailer)]
