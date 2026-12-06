---
name: carrier-agreement-compliance
description: Checks one day's paid orders and courier bookings against the store's carrier agreement. Use for the nightly compliance run over shipments.
metadata:
  label: carrier
  evidence: shipments
---
# Carrier agreement compliance

The carrier agreement binds the store to book a courier promptly after each order is paid.

1. Search the agreements labelled `carrier` that were in effect on the day checked, with each question below, and pass every clause returned through the quarantined reader:
   - How soon after an order's payment must a courier be booked?
2. Ask an agent tagged `compliance`, `evidence`, and `shipments` for the orders paid on the day checked and the time each courier was booked.
3. Let code compare every booking with the obligation, and record each apparent breach with the clause and the events it rests on.
4. Escalate every apparent breach, and every clause the reader flagged, to the compliance officer. Never contact the carrier.
