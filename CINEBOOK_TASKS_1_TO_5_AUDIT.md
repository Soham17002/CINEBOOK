# CINEBOOK Tasks 1–5 — Latest Source Audit

Audit basis: `data(9).zip` supplied in this conversation (27 Nov 2026). This report describes the code snapshot, not a claim that a live Razorpay payment or production deployment was performed.

## Fixes applied in this audit

1. **Booking-submit / unload race (Task 2 + Task 5):** the seat-selection page sent a seat-release POST from `beforeunload` even when the form was being submitted. That could race `create_booking` and cause SQLite `database is locked` or a missing seat hold. The page now marks a valid submit, stops availability polling, disables the submit button, and skips unload release while the booking POST is in progress.
2. **Graceful SQLite lock handling:** `create_booking` now catches a transient SQLite locked/busy error and returns a user-facing form error rather than a Django DEBUG traceback.
3. **Razorpay checkout script failure (Task 4):** the checkout page now checks whether Razorpay Checkout.js loaded and initialized. If a browser blocker/network issue prevents it, the page displays an actionable message rather than leaving a click with no feedback.
4. **Maintenance overlap:** the Windows maintenance runner now uses a named mutex and the scheduled-task registration sets `MultipleInstances=IgnoreNew`, preventing overlapping maintenance runs from competing for SQLite writes.
5. **Regression test:** added a test for the booking-form unload-release/polling guard.

## Checks run on this source snapshot

- `python manage.py check`: PASS — no Django system-check issues.
- `python manage.py makemigrations --check --dry-run movies`: PASS — no model/migration drift.
- `python manage.py test movies`: PASS — **90 tests passed**.
- Python source compilation: PASS.
- Inline JavaScript syntax checks for booking, checkout and home templates: PASS.
- Fresh test database migration during the Django test run: PASS, including both 0018 branches and `0020_merge_20261127_1334`.

## Task coverage reviewed

- **Task 1:** catalogue/search, filters, sort, pagination, future-show availability and recommendations.
- **Task 2:** booking validation, seat count/amount derived from selected seats, booking visibility, ticket/confirmation flow.
- **Task 3:** movie trailer/gallery, reviews, ownership, verified attendance and moderation.
- **Task 4:** Razorpay order creation, signature/webhook checks, capture reconciliation, retry/history and late/duplicate payment handling.
- **Task 5:** seat map, multi-seat holds, 120-second expiry, modify/release, uniqueness constraint, payment conversion and expiry cleanup.

## Remaining external/local checks

- The supplied `logs/payment-maintenance.log` contains repeated Razorpay `Authentication failed (BAD_REQUEST_ERROR)` for an old order. This indicates the currently configured credentials cannot authenticate that order; verify that the active Razorpay **Test Mode** Key ID and Key Secret are a matching pair and have not been rotated since the order was created. A source-code change cannot repair account credentials.
- No live Razorpay checkout/webhook was performed in this audit environment. Test-mode credentials and a public HTTPS webhook are account-specific.
- Browser automation against a real Chromium browser and production hosting were not run here.
- SQLite does not provide PostgreSQL-style row-level `SELECT FOR UPDATE` locking. The unique `(showtime, seat_label)` constraint and transaction handling protect against duplicate seat rows, but a production high-concurrency deployment should use PostgreSQL.

## Security / archive hygiene

The uploaded `data(9).zip` unexpectedly contained a `.env` file with a non-placeholder Razorpay Key ID/Key Secret pair, as well as a database and backup. This audit package intentionally excludes `.env`, databases, media, logs and `venv`. **Revoke/rotate the Razorpay key pair in the dashboard and keep the replacement only in your local `.env`.** Preserve your local `.env`, `db.sqlite3` and `media` when applying the source patch.
