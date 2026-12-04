# CINEBOOK Task 5 — Smart Seat Reservation

## Implemented

- 10 × 10 interactive seat map (A1–J10) with Available, Reserved, and Booked states.
- Live availability refreshes every 5 seconds.
- Multiple seats can be selected in one booking (maximum 10).
- Seat selections are held for 20 minutes and show a countdown. The booking POST refreshes the hold, and the local payment attempt expires after 15 minutes.
- A user can change seats before payment on the seat map or from the checkout page. The booking POST refreshes the hold to a full 20 minutes.
- Holds are released when changed, cancelled, or expired. Expired holds are cleaned on seat-map/seat-selection requests and by the payment-maintenance command.
- Booking creation requires the exact active seats held by the current session; the ticket count and amount are derived from the selected seats.
- Payment capture changes held seats to Booked. Dismissing the Razorpay modal does not release seats immediately because UPI/QR payment may still be processing; the payment-maintenance command reconciles the order. A late captured payment after the seat hold was released is flagged for refund review and cannot take seats away from another booking.
- Django `transaction.atomic()` and a lock on the showtime row serialize reservation changes. A database unique constraint on `(showtime, seat_label)` prevents duplicate seat rows even if concurrent requests race.
- Migration `0018_task5_smart_seat_reservation` creates the reservation table and backfills existing confirmed/pending bookings into seat records.

## Apply to your existing project

1. Back up your CINEBOOK folder.
2. Extract the Task 5 project archive into your existing CINEBOOK project folder and allow source files to be updated.
3. **Keep your existing `.env`, `db.sqlite3`, and `media` folder**. The archive intentionally omits private environment keys, your local database, and generated personal QR/PDF tickets.
4. Open PowerShell in the project folder and run:

   ```powershell
   python manage.py migrate
   python manage.py check
   python manage.py test movies
   ```

5. Restart Django and test a new booking. Select seats, wait/modify the selection, continue to checkout, and confirm that payment converts the seats to Booked.

## Automatic expiry

The existing `expire_pending_payments` command also expires unlinked seat holds. The existing Windows maintenance script runs this command. Since the CINEBOOK Payment Maintenance task was previously disabled, enable it in Task Scheduler or register it again from an elevated/authorized PowerShell session:

```powershell
Enable-ScheduledTask -TaskName "CINEBOOK Payment Maintenance" -TaskPath "\"
```

It should run every minute. The seat map also expires stale holds whenever availability is requested, so seats are not shown as reserved after their 20-minute expiry.

## Verification performed

- Django system check: passed.
- Migration consistency check (`makemigrations --check`): passed.
- Full `movies` test suite: passed (see final test run in this archive's accompanying report).
- Task 5 tests cover competing owners, seat modification, release/reuse, expiry, API status, payment capture, late capture/refund flagging, and booking-page rendering.


## Audit fix (27 Nov 2026)

The booking form now sets a submit-in-progress flag before navigation, stops seat-availability polling, and skips its `beforeunload` release request during the booking POST. This prevents the browser from sending a seat-release write concurrently with booking creation (the reported SQLite `database is locked` path). The payment checkout template also shows a visible message if Razorpay Checkout.js fails to load. The maintenance runner now prevents overlapping runs with a named mutex.
