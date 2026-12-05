# CINEBOOK Cloudinary media storage fix

This patch uses Cloudinary ONLY for booking QR images and PDF tickets. Other media fields and static files keep their existing storage behavior.

## Render environment variables
In Render Dashboard -> your Web Service -> Environment, add:
- `CLOUDINARY_CLOUD_NAME` = Cloudinary Dashboard Cloud Name
- `CLOUDINARY_API_KEY` = Cloudinary Dashboard API Key
- `CLOUDINARY_API_SECRET` = Cloudinary Dashboard API Secret
- `CINEBOOK_PUBLIC_BASE_URL` = `https://cinebook-dc35.onrender.com`

Never commit these credentials to GitHub or paste the API Secret into chat. Keep `DJANGO_DEBUG=False` in production.

## Deploy
1. Extract this ZIP over a copy of your project (keep a backup first); it excludes `.env`, virtual environments, local databases, and generated media.
2. Locally run: `pip install -r requirements.txt`
3. Run: `python manage.py check`
4. Run: `python manage.py makemigrations --check --dry-run` (should report no changes; migration 0022 is included)
5. Run your tests: `python manage.py test`
6. Commit and push the updated project to GitHub.
7. Add the four environment variables above in Render, then deploy.

Run `python manage.py migrate` during deployment. Keep your existing WhiteNoise staticfiles backend and build command; do not switch static files to Cloudinary.

## Existing bookings
Cloudinary does not automatically import files previously stored on Render's local disk. After deploying, old booking rows may still point to local file names. Their QR/PDF assets must be regenerated or migrated. New paid bookings will store QR/PDF files in Cloudinary automatically.

## Repair existing confirmed bookings after deployment
After the Render deploy succeeds and the Cloudinary environment variables are set, open Render Shell and run:

`python manage.py regenerate_booking_artifacts`

This regenerates QR images and PDF tickets for confirmed bookings with captured payments. It clears only the old file references; it does not change booking, seat, or payment records. It uses `CINEBOOK_PUBLIC_BASE_URL` to put the live verification URL inside each QR.
