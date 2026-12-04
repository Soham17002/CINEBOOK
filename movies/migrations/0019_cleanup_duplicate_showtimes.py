from django.db import migrations


def cleanup_duplicate_showtimes(apps, schema_editor):
    ShowTime = apps.get_model("movies", "ShowTime")
    Booking = apps.get_model("movies", "Booking")
    seen = set()
    duplicates_removed = 0
    historical_rows_disabled = 0
    for show in list(ShowTime.objects.order_by("pk")):
        slot = (show.theater_id, show.show_date, show.show_time)
        if slot not in seen:
            seen.add(slot)
            continue
        if Booking.objects.filter(showtime_id=show.pk).exists():
            # Keep the historical foreign-key target intact, but never offer this
            # duplicate slot for new reservations.
            if show.available_seats:
                show.available_seats = 0
                show.save(update_fields=["available_seats"])
            historical_rows_disabled += 1
        else:
            show.delete()
            duplicates_removed += 1


def reverse_cleanup_duplicate_showtimes(apps, schema_editor):
    # Deleted duplicate schedule rows cannot be reconstructed reliably.
    pass


class Migration(migrations.Migration):
    dependencies = [("movies", "0018_repair_gallery_thumbnail_urls")]
    operations = [migrations.RunPython(cleanup_duplicate_showtimes, reverse_cleanup_duplicate_showtimes)]
