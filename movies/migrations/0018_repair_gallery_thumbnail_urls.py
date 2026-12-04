from django.db import migrations


def repair_thumbnail_urls(apps, schema_editor):
    MovieImage = apps.get_model("movies", "MovieImage")
    for old, new in (("/hq1.jpg", "/1.jpg"), ("/hq2.jpg", "/2.jpg"), ("/hq3.jpg", "/3.jpg")):
        rows = MovieImage.objects.filter(image_url__endswith=old).only("pk", "image_url")
        for row in rows.iterator():
            row.image_url = row.image_url[:-len(old)] + new
            row.save(update_fields=["image_url"])


def reverse_repair_thumbnail_urls(apps, schema_editor):
    MovieImage = apps.get_model("movies", "MovieImage")
    for old, new in (("/1.jpg", "/hq1.jpg"), ("/2.jpg", "/hq2.jpg"), ("/3.jpg", "/hq3.jpg")):
        rows = MovieImage.objects.filter(image_url__endswith=old).only("pk", "image_url")
        for row in rows.iterator():
            row.image_url = row.image_url[:-len(old)] + new
            row.save(update_fields=["image_url"])


class Migration(migrations.Migration):
    dependencies = [("movies", "0017_cancel_legacy_unpaid_past_bookings")]
    operations = [migrations.RunPython(repair_thumbnail_urls, reverse_repair_thumbnail_urls)]
