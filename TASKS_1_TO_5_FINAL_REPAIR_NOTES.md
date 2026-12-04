# CINEBOOK Tasks 1–5 — Final Payment/Reservation Repair Notes

## Root cause found in the latest uploaded source

The Task 5 seat service had `HOLD_SECONDS = 120`, while the Razorpay Checkout window was able to remain open for many minutes. The booking/payment code bounded the payment attempt by the remaining seat-hold time. This meant a user could still complete an asynchronous UPI/QR payment after the 2-minute seat reservation had been released. The app correctly avoided creating a duplicate booking, but displayed **Payment Received – Support Required**.

## Repair included

- Seat selection hold changed from 120 seconds to 20 minutes.
- Booking submission renews the seat hold to a full 20 minutes before creating the payment attempt.
- Local Razorpay payment-session default changed to 15 minutes; update the existing local `.env` value to `RAZORPAY_PAYMENT_HOLD_MINUTES=15`.
- Checkout dismissal no longer treats an absent captured payment as proof of failure. The attempt remains pending and seats stay held while the server-side maintenance command reconciles it.
- Booking status page warns customers not to pay again while a payment attempt is still pending.
- Tests updated for refreshed seat holds and safe modal dismissal.

## Prior audit results vs this patch

The uploaded Task 1–5 report stated 90 Django tests passed, system check and migration consistency passed, and source/inline-JavaScript compilation passed on the pre-patch archive. The current final patch adds/updates checks, but this environment lacked Django and network access to install it, so the modified Django suite could not be rerun here. Do not treat the old 90-test result as a pass for the patched code.

## Manual final verification required

In the user's local venv, run:

```powershell
python manage.py migrate
python manage.py check
python manage.py makemigrations --check --dry-run movies
python manage.py test movies
```

Then restart Django and the payment-maintenance task and test one fresh Test Mode booking. Never use real payment credentials/card/UPI for a Test Mode demo.
