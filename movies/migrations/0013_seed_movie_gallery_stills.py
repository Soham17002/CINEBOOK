from urllib.parse import parse_qs, urlparse
import re

from django.db import migrations


def _youtube_video_id(url):
    parsed = urlparse(url or "")
    host = (parsed.hostname or "").lower()
    video_id = ""
    if host in {"youtu.be", "www.youtu.be"}:
        video_id = parsed.path.strip("/").split("/")[0]
    elif host.endswith("youtube.com"):
        if parsed.path == "/watch":
            video_id = parse_qs(parsed.query).get("v", [""])[0]
        else:
            parts = [part for part in parsed.path.split("/") if part]
            if len(parts) >= 2 and parts[0] in {"embed", "shorts", "live"}:
                video_id = parts[1]
    return video_id if re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id) else ""


def seed_movie_gallery_stills(apps, schema_editor):
    Movie = apps.get_model("movies", "Movie")
    MovieImage = apps.get_model("movies", "MovieImage")

    # YouTube exposes timestamped thumbnail frames 1–3 and a default thumbnail.
    # Keep existing Admin-uploaded/curated gallery images and top each movie up to 4.
    variants = ("hq1.jpg", "hq2.jpg", "hq3.jpg", "0.jpg")
    for movie in Movie.objects.all().iterator():
        video_id = _youtube_video_id(movie.trailer_url)
        if not video_id:
            continue
        existing_count = MovieImage.objects.filter(movie_id=movie.pk).count()
        missing = max(0, 4 - existing_count)
        if not missing:
            continue
        already_used = set(
            MovieImage.objects.filter(movie_id=movie.pk)
            .exclude(image_url="")
            .values_list("image_url", flat=True)
        )
        added = 0
        for index, variant in enumerate(variants, start=1):
            image_url = f"https://img.youtube.com/vi/{video_id}/{variant}"
            if image_url in already_used:
                continue
            MovieImage.objects.create(
                movie_id=movie.pk,
                image_url=image_url,
                caption=f"{movie.title} – Gallery still {index}",
                is_primary=False,
                order=existing_count + added,
            )
            added += 1
            if added >= missing:
                break


def reverse_seed_movie_gallery_stills(apps, schema_editor):
    MovieImage = apps.get_model("movies", "MovieImage")
    MovieImage.objects.filter(caption__contains="Gallery still ").delete()


class Migration(migrations.Migration):
    dependencies = [("movies", "0012_task1_task3_media_and_booking_workflow")]

    operations = [migrations.RunPython(seed_movie_gallery_stills, reverse_seed_movie_gallery_stills)]
