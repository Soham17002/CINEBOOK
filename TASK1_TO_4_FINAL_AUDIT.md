# CINEBOOK — Final Audit for Internship Tasks 1–4

Audit source: the uploaded `data(7).zip` project snapshot.

## Overall result

The project source and existing sample database have been audited and updated for Tasks 1–4. Existing movie catalogue and booking history were preserved. The final package excludes the uploaded `.env` file and local virtual environment.

## Task 1 — Movie Discovery and Search

- Movie catalogue, genre/language/release-year/rating filters, city/theatre/show-date/show-time filters, sorting, pagination, autocomplete, recently viewed and recommendations remain in place.
- Invalid or malformed filter values are handled without a server error.
- Only future shows with seats available are offered in discovery and booking selection.
- India local time (`Asia/Kolkata`) is used for show-date checks.
- Demo schedule generation avoids overlapping show slots in the same theatre and does not create a show that has already started today.

## Task 2 — Booking and Ticket Confirmation

- Booking reserves seats inside a database transaction and checks remaining capacity.
- Booking QR/PDF ticket and confirmation email are generated only after verified payment capture.
- Confirmation and ticket downloads remain linked to the correct booking record.
- Old unpaid bookings are not silently promoted to confirmed.

## Task 3 — Movie Management, Trailers, Gallery, Reviews and Ratings

- The current catalogue has 8 movies, each with a trailer URL and 4 gallery entries (32 gallery entries total).
- Movie detail pages include trailer, gallery and review sections.
- Home-page Reviews links point to the movie's `#reviews` section, not Django Admin.
- Review submission remains gated by a confirmed booking, completed show and verified attendance.
- Review submission/edit/report and average-rating updates are covered by Django tests.

## Task 4 — Payment Workflow and Booking Management

- Razorpay Standard Checkout order creation runs on the server.
- Checkout callback signatures and webhook signatures are verified server-side.
- Captured payment is checked against the expected order, amount and currency before the booking is confirmed.
- Authorized payments are tracked separately and captured/reconciled by the server-side maintenance command.
- Failed, cancelled and expired attempts are recorded; seat release is idempotent and respects a short grace period for gateway retry events.
- Retry attempts create separate transaction rows for the same booking.
- Duplicate webhook event IDs are ignored; duplicate/late captures cannot create a second confirmed booking and are flagged for refund review where necessary.
- Profile pages show booking history and all associated payment attempts.
- Windows maintenance scripts are included to run expiry and ticket/email finalization every minute while the PC is on and the user is logged in.

## Database audit

- 8 movies; 4 gallery entries per movie; trailer URL present for all 8 sample movies.
- 4 cities and 16 theatres.
- 672 showtime rows were seeded across a 14-day calendar. At audit time, 656 are still bookable; 16 same-day slots had already started and are filtered out of booking/discovery.
- The uploaded database contained 30 legacy pending bookings and no Task 4 payment transaction rows. These bookings pre-date the Razorpay workflow and have no verified payment. The new migration preserves the records but marks those expired, unpaid reservations as `cancelled`; it does not invent transactions or mark them paid.
- Current Task 4 payment transaction count remains 0 until a real Razorpay Test Mode payment is completed.

## Validation performed

- `python manage.py test movies`: **78 tests passed**.
- `python manage.py check`: passed with no issues.
- `python manage.py makemigrations --check --dry-run`: no model changes detected.
- Migration recovery test from the supplied older database backup: migrations 0015, 0016 and 0017 applied successfully; Django system check passed.
- Browser test source contains 20 Playwright checks. They were skipped in this build environment because the Chromium browser executable is not installed; this is an environment limitation, not a reported pass.

## Required external setup before a live payment demo

- Add fresh Razorpay **Test Mode** Key ID and Key Secret to the user's local `.env` file.
- Configure a public HTTPS webhook URL and matching webhook secret in Razorpay Dashboard.
- Register the included Windows payment-maintenance scheduled task (or run the two management commands through a production scheduler).
- Perform one real Test Mode checkout to verify the account-specific Razorpay credentials and webhook delivery. Automated tests mock the gateway and do not claim a live payment was run.

## Security note

The `.env` file from the uploaded archive was deliberately excluded from the final ZIP. It contained a non-placeholder Razorpay key/secret pair. Rotate those credentials in the Razorpay Dashboard if they were active, and keep new secrets only in the local `.env` file. Never upload or share that file.
