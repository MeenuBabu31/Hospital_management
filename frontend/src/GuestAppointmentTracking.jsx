import { useState } from 'react'
import { ArrowLeft, CalendarDays, CheckCircle2, Clock3, ShieldCheck } from 'lucide-react'
import { chatbotService } from './services.js'
import './guest-tracking.css'

const errorText = (error, fallback) => error?.response?.data?.detail || error?.message || fallback

export default function GuestAppointmentTracking({ onBack }) {
  const [reference, setReference] = useState('')
  const [contact, setContact] = useState('')
  const [challenge, setChallenge] = useState('')
  const [otp, setOtp] = useState('')
  const [trackingToken, setTrackingToken] = useState('')
  const [appointment, setAppointment] = useState(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')

  const requestCode = async (event) => {
    event.preventDefault()
    setBusy(true); setError(''); setMessage('')
    try {
      const result = await chatbotService.requestGuestTrackingOtp({ reference_number: reference.trim(), contact: contact.trim() })
      setChallenge(result.challenge_token)
      setMessage(result.message)
    } catch (requestError) { setError(errorText(requestError, 'We could not start verification. Please try again.')) }
    finally { setBusy(false) }
  }

  const verifyCode = async (event) => {
    event.preventDefault()
    setBusy(true); setError(''); setMessage('')
    try {
      const verified = await chatbotService.verifyGuestTrackingOtp({ challenge_token: challenge, otp: otp.trim() })
      setTrackingToken(verified.tracking_token)
      const details = await chatbotService.guestTrackingDetails({ tracking_token: verified.tracking_token })
      setAppointment(details)
    } catch (requestError) { setError(errorText(requestError, 'Verification failed. Request a new code and try again.')) }
    finally { setBusy(false) }
  }

  const startOver = () => {
    setReference(''); setContact(''); setChallenge(''); setOtp(''); setTrackingToken(''); setAppointment(null); setMessage(''); setError('')
  }

  return <main className="guest-tracking-page">
    <button className="guest-tracking-back" onClick={onBack}><ArrowLeft size={16} /> Back to MediCare</button>
    <section className="guest-tracking-card">
      <span className="guest-tracking-icon"><ShieldCheck size={25} /></span>
      <p className="guest-tracking-eyebrow">SECURE GUEST ACCESS</p>
      <h1>Track your appointment</h1>
      <p className="guest-tracking-intro">Verify using the email address or mobile number you provided when booking. We will send a one time code to the contact already on file.</p>

      {!challenge && !appointment && <form onSubmit={requestCode} className="guest-tracking-form">
        <label>Appointment reference ID<input required maxLength="32" autoComplete="off" value={reference} onChange={(event) => setReference(event.target.value)} placeholder="Enter your reference ID" /></label>
        <label>Registered email or mobile number<input required maxLength="254" autoComplete="off" value={contact} onChange={(event) => setContact(event.target.value)} placeholder="Email address or mobile number" /></label>
        <button disabled={busy}>{busy ? 'Sending code…' : 'Send verification code'}</button>
      </form>}

      {challenge && !appointment && <form onSubmit={verifyCode} className="guest-tracking-form">
        <p className="guest-tracking-note">{message}</p>
        <label>Verification code<input required inputMode="numeric" pattern="[0-9]{6}" maxLength="6" autoComplete="one-time-code" value={otp} onChange={(event) => setOtp(event.target.value.replace(/\D/g, '').slice(0, 6))} placeholder="6 digit code" /></label>
        <button disabled={busy || otp.length !== 6}>{busy ? 'Verifying…' : 'Verify and view appointment'}</button>
        <button type="button" className="guest-tracking-secondary" onClick={startOver}>Start over</button>
      </form>}

      {appointment && <div className="guest-tracking-result">
        <div className="guest-tracking-success"><CheckCircle2 size={19} /> Appointment verified</div>
        <dl>
          <div><dt>Booking number</dt><dd>{appointment.booking_number}</dd></div>
          <div><dt>Doctor</dt><dd>{appointment.doctor_name}</dd></div>
          <div><dt>Department</dt><dd>{appointment.department_name}</dd></div>
          <div><dt>Date</dt><dd><CalendarDays size={16} /> {appointment.appointment_date}</dd></div>
          <div><dt>Time</dt><dd><Clock3 size={16} /> {appointment.start_time}–{appointment.end_time}</dd></div>
          <div><dt>Status</dt><dd>{appointment.status}</dd></div>
        </dl>
        <p className="guest-tracking-note">{appointment.confirmation_message}</p>
        <button className="guest-tracking-secondary" onClick={startOver}>Track another appointment</button>
      </div>}

      {message && !appointment && !challenge && <p className="guest-tracking-note">{message}</p>}
      {error && <p className="guest-tracking-error" role="alert">{error}</p>}
      <p className="guest-tracking-privacy">Appointment details appear only after the one time code is verified.</p>
    </section>
  </main>
}
