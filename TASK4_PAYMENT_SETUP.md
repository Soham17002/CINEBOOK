# CINEBOOK – Task 4: Payment Workflow & Booking Management

## What is included

- Razorpay Standard Checkout using server-created Orders (INR).
- Server-side checkout signature verification and server-to-server payment status fetch.
- Authorized payments are captured server-side before a booking can become confirmed.
- Signed Razorpay webhooks for `payment.captured`, `payment.failed`, and `order.paid`.
- Duplicate webhook event protection using Razorpay's event ID, plus a separate booking-level payment guard.
- Payment attempts stored independently, including order ID, payment/transaction ID, amount, currency, created/authorized/captured/failed/cancelled/expired status, error details and a privacy-filtered provider response (no card, UPI or customer contact data).
- Seat holds are deducted when a booking is created; verified failure, checkout cancellation or expiry releases them once.
- Payment retry creates another attempt for the same booking and re-reserves seats only if capacity remains.
- A late or duplicate captured payment is recorded and flagged for refund review; it never creates another booking.
- Authenticated users can view bookings and all payment attempts at `/profile/`.
- PDF ticket, QR ticket and confirmation email are created/sent only after server-side payment capture verification.
- Admin cannot manually confirm an unpaid booking. Admin can continue to verify attendance for completed shows.

## 1. Razorpay Test Mode keys

1. Create/sign in to a Razorpay account and switch to **Test Mode**.
2. Open the Razorpay Dashboard API Keys section and generate a Test Key ID and Test Key Secret.
3. Enable automatic payment capture in Razorpay Dashboard payment capture settings (recommended by Razorpay). CINEBOOK also attempts server-side capture when the Checkout callback reports an authorised payment.
4. Copy `.env.example` to `.env` in the same folder as `manage.py`.
5. Put your Test Key ID and Secret into `.env`. Never commit or share `.env`.

Example (replace with your own keys; do not use these placeholder values):

```env
DJANGO_SECRET_KEY=replace_with_a_long_random_secret_key
DJANGO_DEBUG=True
CINEBOOK_TIME_ZONE=Asia/Kolkata
RAZORPAY_KEY_ID=rzp_test_your_key_id
RAZORPAY_KEY_SECRET=your_test_key_secret
RAZORPAY_WEBHOOK_SECRET=your_webhook_secret
RAZORPAY_CURRENCY=INR
RAZORPAY_PAYMENT_HOLD_MINUTES=15
RAZORPAY_FAILURE_GRACE_MINUTES=3
CINEBOOK_PUBLIC_BASE_URL=http://127.0.0.1:8000
# For a deployed domain only, set the allowed host and HTTPS origin:
# CINEBOOK_ALLOWED_HOSTS=your-domain.example
# CINEBOOK_CSRF_TRUSTED_ORIGINS=https://your-domain.example
```

The Django settings file reads this simple `.env` file automatically. No new Python payment SDK is required; the server calls Razorpay's REST API using Python's standard library.

## 2. Database and local run

```powershell
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py check
python manage.py runserver
```

The existing `db.sqlite3` is retained in this project package. Back it up before applying migrations to any database with important local records.

## 3. Configure Razorpay Webhooks

In Razorpay Dashboard **Test Mode → Webhooks**, add the public HTTPS URL:

`https://YOUR-LIVE-DOMAIN/payments/razorpay/webhook/`

Set a webhook secret and copy the same secret to `RAZORPAY_WEBHOOK_SECRET` in `.env`. Subscribe to:

- `payment.captured`
- `payment.failed`
- `order.paid`

The webhook must reach your public server. Razorpay cannot call a private `127.0.0.1` address. For a deployment, set `CINEBOOK_ALLOWED_HOSTS` and `CINEBOOK_CSRF_TRUSTED_ORIGINS` to your domain in `.env`. For local webhook testing, expose the development server through a secure public HTTPS tunnel, or test the checkout callback locally and test webhooks after deployment.

## 4. Test the full flow

1. Select a show and submit the booking form.
2. CINEBOOK reserves the selected number of seats and creates the order on the server.
3. Razorpay Checkout opens in Test Mode.
4. Complete a successful test payment. CINEBOOK verifies the Checkout signature, fetches the payment from Razorpay, captures an authorised payment if necessary, and confirms the booking only after status is `captured`.
5. Check the booking success page, PDF/QR ticket, email, and `/profile/` payment history.
6. Run a failed or cancelled test attempt. Confirm that the transaction is recorded and the held seats are released.
7. Use **Retry Payment** to create a new order for the same booking. The reservation is re-created only if seats are still available.
8. Send duplicate webhook events with the same event ID in a webhook test tool. The event should be acknowledged without confirming a second booking.

## 5. Expire abandoned holds automatically on Windows

The local payment session expires after the configured number of minutes (15 by default); the selected seats are held for 20 minutes to protect the checkout window. Dismissing the Checkout modal does not immediately release the seats because asynchronous UPI/QR payments may still be processing. A `payment.failed` notification has a short grace period because Razorpay documents UPI retry flows where a failed event can be followed by a captured event for the same attempt. The commands below must run periodically; otherwise an abandoned seat hold can remain until the next manual run.

For Windows, open PowerShell in the project root and register the included one-minute scheduled task:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\register-payment-maintenance.ps1
```

The task runs while your Windows account is logged in and the PC is on. It writes output to `logs\payment-maintenance.log`. If you do not want to install the scheduled task, you can run the two commands manually:

```powershell
python manage.py expire_pending_payments
python manage.py finalize_paid_bookings
```

The expiry command checks Razorpay before releasing seats. If the gateway is temporarily unavailable, it leaves the hold untouched and retries the next time the command runs. The finalization command creates PDF/QR tickets and sends any initial confirmation email for captured bookings confirmed by webhook after the customer left the checkout page.

To remove the scheduled task later, run:

```powershell
Unregister-ScheduledTask -TaskName "CINEBOOK Payment Maintenance" -Confirm:$false
```

## Security notes

- Do not put the Key Secret or Webhook Secret into HTML or JavaScript. Only the public Key ID is rendered into the checkout page.
- Webhook signatures are calculated against the exact raw request body.
- Booking confirmation does not trust the browser's success message alone.
- The booking and payment state transitions are protected with database transactions and row locks; payment confirmations are idempotent.
- A captured charge that arrives after the seat hold is already released is recorded as requiring refund review, rather than confirming a booking for unavailable seats.
