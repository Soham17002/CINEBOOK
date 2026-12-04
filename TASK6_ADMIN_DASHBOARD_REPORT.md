# CINEBOOK — Task 6 Admin Business Analytics Dashboard

## Project status

Task 6 has been integrated into the latest CINEBOOK Task 1–5 source archive uploaded on 27 November 2026. The original Task 1–5 booking, seat-reservation and Razorpay flow is preserved.

## Dashboard URLs

- Django Admin: `http://127.0.0.1:8000/admin/`
- Business Analytics: `http://127.0.0.1:8000/admin/analytics/`
- CSV export: available from the dashboard

## Task 6 features

- Daily (today), weekly, monthly, yearly and selected-range captured revenue, refunds, net revenue and payment count
- Booking trends and confirmed/cancelled/pending booking counts
- Theater occupancy by show date, disambiguated by theater name and city/state so identically named branches are not visually merged
- Most-booked movies and top-performing theaters, grouped by distinct theater branch (theater ID + city)
- Peak booking hours
- Cancellation and refund statistics, including refund-review captures
- User growth by day/week/month
- Custom date range filters
- Streaming CSV export

## Security and admin access

The dashboard and CSV endpoint require Django staff authentication and the `movies.view_business_analytics` permission. Superusers have access; staff accounts must be explicitly granted this permission. Staff without permission receive HTTP 403; unauthenticated users are sent to Django Admin login.

Create an admin account in the local project:

```powershell
python manage.py createsuperuser
```

To grant dashboard access to an existing staff user, run:

```powershell
python manage.py shell
```

```python
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission

permission = Permission.objects.get(
    codename="view_business_analytics",
    content_type__app_label="movies",
)
group, _ = Group.objects.get_or_create(name="CINEBOOK Analytics Admins")
group.permissions.add(permission)

user = get_user_model().objects.get(username="YOUR_STAFF_USERNAME")
user.is_staff = True
user.groups.add(group)
user.save(update_fields=["is_staff"])
```

### Admin credentials for the evaluator report

Fill these values after creating the local admin account. Credentials cannot be prefilled because the admin account/password belongs to the local database and was not supplied in the source archive.

- Admin URL: `http://127.0.0.1:8000/admin/`
- Analytics URL: `http://127.0.0.1:8000/admin/analytics/`
- Admin username: **[FILL IN YOUR CREATED ADMIN USERNAME]**
- Admin password: **[FILL IN / SHARE PRIVATELY WITH EVALUATOR]**

Do not commit the real password, `.env`, database or payment keys to a public GitHub repository. Use a private report copy to share credentials with the evaluator.

## ORM and performance optimization

- Metrics are computed using Django ORM database-side `Count`, `Sum`, filtered aggregates and grouped querysets.
- Dashboard metrics do not iterate or materialize all booking records.
- Date filters use inclusive local dates converted to half-open datetime bounds (`>= start`, `< next day`) to keep timestamp predicates index-friendly.
- CSV uses `StreamingHttpResponse` and yields grouped report rows. It exports confirmed-booking counts separately from confirmed ticket counts, includes cancellation rate, and uses the same branch-specific theater labels as the dashboard.
- Occupancy percentages display two decimal places; progress-bar widths are capped at 100% while the underlying percentage remains accurate.
- Revenue subtracts only refunds marked `processed`; pending/failed refunds are not deducted from net revenue.
- Top movie/theater outputs are limited to 10; hour groups are limited to 24; trends group by day, week or month according to the range.
- Added indexes:
  - Booking `(created_at, status)`
  - Payment `(status, captured_at)`
  - Payment `(refund_status, captured_at)`
  - Payment `(refund_status, refunded_at)`
  - Showtime `(show_date, theater)`
  - User `date_joined` index (added by migration when the configured user model has that field)

## 100,000-booking benchmark

Measured with Django 6.1.3 on an in-memory SQLite test database, using 100,000 synthetic confirmed booking rows bulk-inserted in batches of 2,000:

| Metric | Measured |
|---|---:|
| Synthetic booking insertion | 15.362 seconds |
| Dashboard aggregate runtime | 0.836 seconds |
| SQL queries during analytics | 21 |
| Result | Passed; total and confirmed counts both returned 100,000 |

This is a reproducible development benchmark, not a production database SLA. Runtime will vary with hardware, database engine, indexes and selected date range. The test uses an isolated Django test database and rolls back its data.

Run the optional scale test on the project:

```powershell
$env:CINEBOOK_RUN_100K_ANALYTICS="1"
python manage.py test movies.test_task6_analytics_scale -v 2
Remove-Item Env:CINEBOOK_RUN_100K_ANALYTICS
```

## Verification results on the integrated source

- `python manage.py check` — passed
- `python manage.py makemigrations --check --dry-run movies` — passed; no model changes detected
- `python manage.py test movies` — 98 tests discovered; 97 passed and 1 opt-in 100k scale test skipped by default
- Two additional regression tests cover same-named theater branches across cities and ensure pending refunds are not deducted from net revenue
- Opt-in 100k analytics test — passed (100,000 rows, 0.836 seconds aggregate runtime, 21 analytics queries)
- Migration `0021_task6_admin_analytics` applied successfully in the test database

The test suite was run against the integrated source in an isolated test database. This runner could not load the Windows-only Pillow binary shipped in the uploaded virtual environment; a temporary test-only image stub allowed Django, migrations and application logic tests to run, but does not validate actual QR bitmap encoding. The uploaded Windows environment has Pillow installed; run the same commands there to verify native QR/PDF image handling before final submission. No production database rows were modified by the tests.

## Refund handling

Refund status is recorded on the payment transaction (`refund_status`, `refund_amount`, `refund_reference`, `refunded_at`). Verify the refund in the Razorpay dashboard before marking it processed. The analytics dashboard tracks refunds; it does not initiate gateway refunds.

## Apply to the existing CINEBOOK folder safely

1. Back up `D:\Downloads\CINEBOOK`.
2. Extract the final Task 1–6 source ZIP and copy its source files over the existing project.
3. Preserve your local `.env`, `db.sqlite3`, virtual environment and media files.
4. Run:

```powershell
python manage.py migrate
python manage.py check
python manage.py makemigrations --check --dry-run movies
python manage.py test movies
```

5. Create/confirm your admin account and open the analytics URL.
