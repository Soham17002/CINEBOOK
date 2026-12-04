# CINEBOOK — Tasks 1–5 Final Repair Package

This package includes the CINEBOOK Tasks 1–5 source and the final payment/seat-hold repair.

## Important: preserve your local data

Before copying source files into your existing project, back up the whole folder.

**Keep your own `.env` and `db.sqlite3`.** This repair package intentionally does not include either file, your virtual environment, logs, or generated ticket/QR files.

## Apply to the existing Windows project

1. Extract this ZIP.
2. Copy its project files into your existing `D:\Downloads\CINEBOOK` folder and allow source/template files to be replaced.
3. Keep your current `.env`, `db.sqlite3`, and any existing media assets.
4. In your `.env`, set the payment hold to 15 minutes (do not share the file):

   ```env
   RAZORPAY_PAYMENT_HOLD_MINUTES=15
   ```

   Keep the Razorpay Test Mode Key ID and Secret from the same active test-key pair. Do not paste them into chat or commit `.env`.
5. In the project PowerShell with the venv active, run:

   ```powershell
   python manage.py migrate
   python manage.py check
   python manage.py makemigrations --check --dry-run movies
   python manage.py test movies
   ```

6. Restart the Django server and the payment-maintenance task.
7. Test one fresh booking with Razorpay Test Mode. Use the provider's test UPI/card flow only; never use a real card, UPI PIN, bank OTP, or real-money UPI payment in Test Mode.

## Payment/seat-hold repair

The uploaded source used a **120-second seat hold**, while Razorpay Checkout can remain open for several minutes. This allowed a payment to be captured after the seat hold was released. The repair:

- Extends temporary seat holds to 20 minutes.
- Refreshes the hold when the booking form is submitted, so selecting seats slowly does not leave a nearly expired hold at checkout.
- Sets the local payment session to 15 minutes by default, with the longer seat hold protecting the payment window.
- Does not release seats merely because the Razorpay modal was dismissed; asynchronous UPI/QR payments may still be processing. The maintenance command reconciles the order before expiry/release.
- Keeps late/duplicate captured payments flagged for refund review rather than creating duplicate bookings.

## Existing captured test payment

Your screenshot showed ₹600 as **Captured** but the booking as **Cancelled**. If this was Razorpay Test Mode, it is a simulated transaction and no real ₹600 was taken. Do not make another payment against that cancelled booking. Use a fresh booking after applying this repair.

## Maintenance task

The Windows `CINEBOOK Payment Maintenance` scheduled task should run every minute while the computer is on and your account is logged in. If you previously disabled it, re-enable it:

```powershell
Enable-ScheduledTask -TaskName "CINEBOOK Payment Maintenance" -TaskPath "\"
```

If the task is not registered, use the included registration script as documented in `TASK4_PAYMENT_SETUP.md`.

## Validation note

The source archive's prior Task 1–5 audit reported 90 passing Django tests before this final timeout/dismissal patch. This repair environment does not have Django installed and cannot access package indexes, so the updated test suite could not be executed here. Python source compilation is checked separately; run the Django commands above in your local venv before treating the build as fully validated.

For deployment, configure a public HTTPS webhook and use PostgreSQL for reliable concurrent reservations. Local SQLite is suitable for development, not high-concurrency production.
