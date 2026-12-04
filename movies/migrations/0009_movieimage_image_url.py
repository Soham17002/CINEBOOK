from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("movies", "0008_task3_movie_management_reviews")]

    operations = [
        migrations.AlterField(
            model_name="movieimage",
            name="image",
            field=models.ImageField(blank=True, upload_to="movie_gallery/%Y/%m/"),
        ),
        migrations.AddField(
            model_name="movieimage",
            name="image_url",
            field=models.URLField(blank=True, help_text="Optional direct image URL. Use either an uploaded image or an image URL."),
        ),
    ]
