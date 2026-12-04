# CINEBOOK – Task 1, 2 & 3 audit/fix

This package was rebuilt from the uploaded `data(6).zip` project. It includes the uploaded SQLite database and `media/` assets, but intentionally excludes the Windows `venv/` folder. Recreate the environment from `requirements.txt` if needed.

## Verified in this repair

- Django test suite: **51 tests passed** after the review navigation and gallery updates.
- `python manage.py check`: no issues.
- `python manage.py makemigrations --check --dry-run movies`: no model/migration drift.
- Migrations `0012_task1_task3_media_and_booking_workflow` and `0013_seed_movie_gallery_stills` applied successfully to a copy of the uploaded database; all 30 existing bookings were preserved.
- Trailer URLs were seeded for the eight movies in the uploaded sample catalogue, only where the saved trailer field was blank.

## Task 1 fixes

- Movie autocomplete now uses Django's actual `movie_suggestions` URL instead of the incorrect hard-coded `/suggestions/` path.
- Recommendation/history images and movie detail similar/trending/recently-released cards preserve the full poster image (`object-fit: contain`) rather than cropping it.
- Task 2 booking confirmation now syncs registered-user booking history used by Task 1 recommendations.

## Task 2 fixes

- Admin has a booking-confirmation action. Select only bookings whose payment has been checked, then choose **Confirm selected booking requests (only after payment is checked)**. The status changes to confirmed and a confirmation-status email is sent.
- Booking success page now clearly distinguishes pending, confirmed, and cancelled states.
- Confirmation email content/subject reflects pending vs confirmed status.

## Task 3 fixes

- Default trailer links are supplied for the uploaded catalogue; saved Admin trailer URLs take precedence. Movie detail has an embedded player and a direct **Watch trailer on YouTube** link as a fallback if the browser blocks embedded playback.
- Poster/gallery and similar/trending/recently-released cards no longer crop artwork.
- Home movie cards now have a dedicated **Reviews** link to jump directly to that movie's viewer reviews. Movie detail also has a top navigation link and **View Reviews / Write a Review** jump button.
- The locked state no longer shows a disabled dummy form with an unclickable submit button. The real review form appears only after a registered user's booking is confirmed, the full movie duration has elapsed, and attendance is verified. The admin attendance action refuses to verify a booking while its movie is still running.
- Gallery images were seeded for all eight movies in the uploaded catalogue: four images per movie (preserving the two existing 3 Idiots images). The additional stills use YouTube trailer frame thumbnail URLs and a browser fallback to the standard numbered thumbnail when a high-resolution frame is unavailable.
- Admin booking actions support confirmation and attendance verification. Average rating is updated from visible reviews.
- Poster/trailer/gallery URL fields support longer URLs (500 characters).

## Run locally

```powershell
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py check
python manage.py test movies
python manage.py runserver
```

Open `http://127.0.0.1:8000/` on the laptop.

## Unlock a review for a real booking

The uploaded database contains 30 pending bookings. They are not eligible for review yet. Do not confirm all of them just for testing (the action sends confirmation emails).

1. Django Admin → Movies → Bookings.
2. Select one booking that belongs to the registered account and choose **Confirm selected booking requests (only after payment is checked)**.
3. After the full movie duration has elapsed, select that same confirmed booking and choose **Verify attendance for selected completed bookings** only after you confirm the viewer attended. The action deliberately leaves in-progress shows unverified.
4. Refresh that movie's detail page while logged in as the same registered user. The review form should now be enabled.
5. Submit a rating (1–10), optional title, and a review body of at least 10 characters. The movie's average rating updates automatically.

Guest bookings are not automatically linked to registered accounts, so use a booking created while logged in for the verified-review workflow.

## Database note

The ZIP includes the database snapshot from the uploaded project, migrated through `0013`. If your local `db.sqlite3` has newer data than the uploaded snapshot, keep your newer database and run `python manage.py migrate` rather than overwriting it with the bundled copy.
