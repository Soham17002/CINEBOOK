## 🚀 Live Demo

**Live Website:** https://cinebook-six-iota.vercel.app/

**GitHub Repository:** https://github.com/Soham17002/CINEBOOK

**Backup Deployment:** https://cinebook-dc35.onrender.com/

## Project Overview

CINEBOOK is a Django-based movie discovery and online ticket booking platform with seat selection, Razorpay payment, PDF ticket generation and QR code verification.
# CINEBOOK — Tasks 1–6 Final Integrated Source

This package is built from the latest CINEBOOK source archive supplied by the project owner. Task 6 Business Analytics is integrated into the same Django project; it is not a separate demo project.

## Keep local data safe

This source package intentionally excludes:
- `.env` and Razorpay credentials
- `db.sqlite3` and SQLite WAL files
- Python virtual environment
- logs and generated booking QR/ticket files
- caches and compiled Python files

**Keep your existing `.env`, `db.sqlite3`, virtual environment and media files.** The package includes project source, migrations, templates, tests and project documentation.

## Apply on Windows

1. Back up `D:\Downloads\CINEBOOK`.
2. Extract this ZIP and copy files into the existing project folder, allowing source files to be replaced.
3. Do not overwrite or delete your `.env` or `db.sqlite3`.
4. With the project venv active, run:

```powershell
python manage.py migrate
python manage.py check
python manage.py makemigrations --check --dry-run movies
python manage.py test movies
```

5. Create an admin account if needed:

```powershell
python manage.py createsuperuser
```

6. Start Django and visit:
   - Admin: `http://127.0.0.1:8000/admin/`
   - Task 6 dashboard: `http://127.0.0.1:8000/admin/analytics/`

## Task 6

Dashboard includes revenue summaries (today/week/month/year/custom range), booking trends, theater occupancy with city-qualified branch names, top movies/theaters, peak booking hours, cancellation/refund statistics, user growth, and streaming CSV export. Net revenue deducts only processed refunds; pending/failed refunds remain visible without prematurely reducing revenue. Occupancy is shown to two decimal places.

Access is protected by Django staff authentication and the custom `movies.view_business_analytics` permission. Admin setup, credentials report instructions, ORM/index explanations and measured 100k benchmark are in `TASK6_ADMIN_DASHBOARD_REPORT.md`.

## Performance verification

Integrated Task 1–6 source: 97 standard tests passed; 1 optional 100,000-booking scale test is skipped in the normal suite. The opt-in 100k test passed with 21 analytics queries and 0.836 seconds aggregate runtime in an in-memory SQLite test database. Regression coverage includes theater branch/city disambiguation and processed-only refund deductions. The Linux verification runner used a temporary image stub because the uploaded Pillow binary is Windows-only; native QR/PDF image handling should be rechecked in the included Windows virtual environment. See the report for full environment caveats.

Run the scale test locally if desired:

```powershell
$env:CINEBOOK_RUN_100K_ANALYTICS="1"
python manage.py test movies.test_task6_analytics_scale -v 2
Remove-Item Env:CINEBOOK_RUN_100K_ANALYTICS
```

## Final submission checklist

- GitHub repository URL
- Public live website URL
- Project report
- Admin username/password filled into a private evaluator copy of the report

Never publish admin passwords, `.env`, database files or Razorpay secrets in a public repository.
