# OP fee configuration

OP registration and renewal fees are recorded in `patients_op_payment`. Each paid fee
starts a 14-calendar-day validity period on the successful payment's local date; the
valid-through date is inclusive. Cash payments are recorded by an authorized
receptionist. Historical payment rows are retained when a patient account is deleted.

Online checkout uses Razorpay when all three environment variables are configured:

- `RAZORPAY_KEY_ID`
- `RAZORPAY_KEY_SECRET`
- `RAZORPAY_WEBHOOK_SECRET`

Configure the provider webhook URL as `/api/v1/patients/op/webhook/` and subscribe to
`payment.captured` and `payment.failed`. Browser callbacks are verified by the backend
against Razorpay's API before validity is activated. Webhooks require a valid provider
signature. With missing credentials, the API creates a pending online attempt and tells
the patient to pay cash at reception; no pending online attempt grants OP validity.
