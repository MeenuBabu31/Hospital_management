# SMS delivery configuration

Email remains the only OTP channel in this deployment. `OTP_SMS_ENABLED` defaults
to `false`, so registration, email verification, password reset, and change-password
OTP workflows do not depend on an SMS provider.

The notification transport layer keeps email delivery in `EmailDeliveryService`
and SMS delivery in `SMSService`. A future webhook provider can be configured with:

- `SMS_PROVIDER=webhook`
- `SMS_WEBHOOK_URL` for the provider endpoint
- `SMS_API_KEY` for bearer authentication, when required by that provider
- `OTP_SMS_ENABLED=true` only after the provider has been configured and verified

The webhook receives JSON with `to` and `message` fields. Provider failures return
an unsuccessful delivery result and log only the error type. OTPs and credentials
are not logged. SMS is not considered enabled or verified by this configuration
documentation; a real provider must be supplied and tested first.
