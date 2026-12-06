---
name: payment-agreement-compliance
description: Checks captured payments, settlement batches, and refused refunds against the store's payment-processing agreement. Use for the nightly compliance run over payment records.
metadata:
  label: payments
  evidence: settlements
---
# Payment-processing agreement compliance

The payment-processing agreement binds the store to submit captured payments for settlement promptly, and to refund a cancelled order before its payment is settled.

1. Search the agreements labelled `payments` that were in effect on the day checked, with each question below, and pass every clause returned through the quarantined reader:
   - How soon must captured payments be submitted for settlement?
   - When must the payment of a cancelled order be refunded?
2. Ask an agent tagged `compliance`, `evidence`, and `settlements` for the payments whose deadline falls on the day checked, with the batch that submitted each one, and for the refunds refused that day.
3. Let code count the business days and compare every payment and refusal with the obligations, and record each apparent breach with the clause and the records it rests on.
4. Escalate every apparent breach, and every clause the reader flagged, to the compliance officer. Never contact the processor.
