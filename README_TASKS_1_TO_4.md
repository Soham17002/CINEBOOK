# CINEBOOK — Updated Project (Tasks 1–4)

## Run on Windows

1. Extract this ZIP into a new folder (for example `D:\Downloads\CINEBOOK_FIXED`).
2. Open PowerShell in that folder.
3. Create and activate a virtual environment, then install dependencies:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

4. Copy `.env.example` to `.env` and enter your own Razorpay **Test Mode** keys. Keep `.env` private.
5. Run:

```powershell
python manage.py migrate
python manage.py check
python manage.py test movies
python manage.py runserver
```

6. Open `http://127.0.0.1:8000/`.

## Test Razorpay without real money

On checkout choose UPI and enter `success@razorpay` for a simulated success. Use `failure@razorpay` only to test the failed-payment flow. Do not enter real card details, UPI PIN or bank OTP.

## Important

- The package intentionally excludes the old `venv`, `.env`, logs and generated ticket/QR files.
- The bundled SQLite database is a cleaned copy of the uploaded snapshot. Back up your local `db.sqlite3` before replacing it if you have newer bookings or data.
- Configure a public HTTPS Razorpay webhook URL before testing webhooks or deploying.
- See `TASK1_TO_4_FINAL_AUDIT.md` and `TASK4_PAYMENT_SETUP.md` for full details.
