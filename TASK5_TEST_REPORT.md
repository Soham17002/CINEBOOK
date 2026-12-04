# CINEBOOK Task 5 — Verification Report

## Automated checks (base Task 5 audit before final payment timeout patch)

- Django `manage.py check`: PASS
- Django `makemigrations --check --dry-run movies`: PASS (no model/migration drift)
- Python source compilation: PASS
- Inline JavaScript syntax checks: PASS
- Full Django `movies` test suite: **90 tests passed**
- Fresh test database migrations: PASS, including Task 5 migration and merge migration.

## Task 5 coverage

- Seat map page renders
- Seat availability API identifies the current session's seats and other users' holds
- Two owners cannot reserve the same seat
- Seat selection can be modified and removed seats are returned to inventory
- Released seats can be reserved again without creating duplicate seat records
- Expired 20-minute holds are released
- Pending booking holds expire as a unit and release inventory once
- Payment capture converts reserved seats to booked
- Late payment capture after expiry is flagged for refund review and does not reclaim seats
- Checkout allows the customer to change seats before payment
- Booking submit no longer races a `beforeunload` seat-release request

## Notes

The automated suite uses a temporary SQLite test database and mocked gateway responses. It does not prove that your Razorpay account credentials, webhook delivery, or public deployment are working. The uploaded maintenance log showed an authentication failure for an existing order; use a matching, active Razorpay Test Mode key pair before testing the gateway again.

SQLite does not implement row-level `SELECT FOR UPDATE` locks. A unique constraint on `(showtime, seat_label)` prevents duplicate seat records, but PostgreSQL is recommended for a public, high-concurrency deployment.
