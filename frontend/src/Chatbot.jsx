
import { useEffect, useRef, useState } from 'react'
import { Bot, CalendarDays, LoaderCircle, Send, X } from 'lucide-react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { chatbotService, departmentService, doctorService } from './services.js'
import { results } from './api.js'
import { formatDateReadable, formatTime12Hour } from './formatters.js'
import './chatbot.css'

const todayLocal = () => {
  const date = new Date()
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
}

export default function Chatbot({ user, inline = false, onNavigate }) {
  const patientMode =
    user?.primary_role === 'PATIENT' &&
    user.permissions?.includes('chatbot.patient_assistant.use')

  const [open, setOpen] = useState(inline)
  const [messages, setMessages] = useState([{
    role: 'assistant',
    content: patientMode
      ? 'Hi! I can answer hospital questions and help you check appointment availability.'
      : 'Hello! Ask me about hospital departments, doctors, live slot availability, or book an appointment as a guest.',
  }])
  const [text, setText] = useState('')
  const [loading, setLoading] = useState(false)
  const [bookingOpen, setBookingOpen] = useState(false)
  const [departments, setDepartments] = useState([])
  const [doctors, setDoctors] = useState([])
  const [department, setDepartment] = useState('')
  const [doctor, setDoctor] = useState('')
  const [date, setDate] = useState('')
  const [slots, setSlots] = useState([])
  const [slot, setSlot] = useState('')
  const [reason, setReason] = useState('')
  const [guestName, setGuestName] = useState('')
  const [guestEmail, setGuestEmail] = useState('')
  const [guestPhone, setGuestPhone] = useState('')
  const [guestChannel, setGuestChannel] = useState('')
  const [guestOtpSent, setGuestOtpSent] = useState(null)
  const [guestOtp, setGuestOtp] = useState('')
  const [proposal, setProposal] = useState(null)
  const [workflowLoading, setWorkflowLoading] = useState(false)
  const [error, setError] = useState('')

  const endRef = useRef(null)

  const visibleDoctors = doctors.filter(
    (entry) => !department || String(entry.department) === String(department)
  )

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages, loading, bookingOpen, proposal, guestOtpSent])

  async function send(event) {
    event.preventDefault()

    const message = text.trim()
    if (!message || loading) return

    setText('')
    setError('')

    const history = messages
      .filter((item) => ['user', 'assistant'].includes(item.role))
      .slice(-8)
      .map(({ role, content }) => ({ role, content }))

    setMessages((current) => [
      ...current,
      { role: 'user', content: message },
    ])

    setLoading(true)

    try {
      const payload = { message, history }

      if (proposal?.proposal_token) {
        payload.pending_proposal_token = proposal.proposal_token
      }

      const response = patientMode
        ? await chatbotService.patientMessage(payload)
        : await chatbotService.publicMessage(payload)

      setMessages((current) => [
        ...current,
        {
          role: 'assistant',
          content: response.appointment
            ? `${response.reply || 'Your appointment is confirmed.'} Reference: ${response.appointment.reference_number}. Booking number: ${response.appointment.booking_number}. Doctor: ${response.appointment.doctor_name}. Department: ${response.appointment.department}. Date: ${response.appointment.appointment_date} at ${response.appointment.start_time}. You can later select Track Appointment on the MediCare home page and verify using the email or mobile number provided during booking.`
            : response.reply || 'Sorry, I could not generate a response.',
          provider: response.provider,
        },
      ])

      if (response.proposal) {
        setProposal(response.proposal)
        setReason(response.proposal.reason || '')
        setGuestChannel(response.proposal.available_channels?.[0] || '')
        setGuestOtpSent(null)
        setGuestOtp('')
        setSlots([])
        setSlot('')
        setBookingOpen(true)
      }

      if (response.otp_sent && !patientMode) {
        setGuestOtpSent((current) => current || { otp_sent: true })
        setBookingOpen(true)
      }

      if (response.appointment) {
        setProposal(null)
        setGuestOtpSent(null)
        setGuestOtp('')
        setSlots([])
        setSlot('')
        setBookingOpen(false)
      }
    } catch (requestError) {
      setError(requestError.message || 'Unable to contact the assistant.')
      setText((current) => current || message)
    } finally {
      setLoading(false)
    }
  }

  async function startBooking() {
    setBookingOpen(true)
    setProposal(null)
    setGuestOtpSent(null)
    setGuestOtp('')
    setGuestChannel('')
    setError('')
    setDepartments([])
    setDoctors([])
    setDepartment('')
    setDoctor('')
    setDate('')
    setSlots([])
    setSlot('')
    setReason('')
    setWorkflowLoading(true)

    try {
      const [departmentData, doctorData] = await Promise.all([
        departmentService.publicList(),
        doctorService.list({ is_available: true }, true),
      ])

      setDepartments(results(departmentData))
      setDoctors(results(doctorData).filter((entry) => entry.is_available))
    } catch (requestError) {
      setError(requestError.message)
    } finally {
      setWorkflowLoading(false)
    }
  }

  async function loadSlots(event) {
    event.preventDefault()
    setError('')
    setSlot('')
    setWorkflowLoading(true)

    try {
      const result = patientMode
        ? await doctorService.slots(doctor, date)
        : await chatbotService.guestSlots({ doctor_id: doctor, appointment_date: date })
      setSlots(result.slots || [])

      if (!result.slots?.length) {
        const explanation = result.availability_explanation || 'No available times were returned for that date.'
        const next = result.next_available_slot
        setError(`${explanation}${next ? ` Next available: ${next.date} at ${next.start_time}.` : ''}`)
      }
    } catch (requestError) {
      setSlots([])
      setError(requestError.message)
    } finally {
      setWorkflowLoading(false)
    }
  }

  async function requestBooking(event) {
    event.preventDefault()
    setError('')

    if (!patientMode && !guestEmail.trim() && !guestPhone.trim()) {
      setError('Please enter an email address or mobile number for OTP verification.')
      return
    }

    setWorkflowLoading(true)

    try {
      const result = patientMode
        ? await chatbotService.createBookingProposal({
          doctor_id: doctor,
          appointment_date: date,
          start_time: slot,
          reason,
        })
        : await chatbotService.createGuestProposal({
          doctor_id: doctor,
          appointment_date: date,
          start_time: slot,
          guest_name: guestName,
          guest_email: guestEmail,
          guest_phone: guestPhone,
          reason,
        })

      setProposal(result)
      setGuestChannel(result.available_channels?.[0] || '')
      setGuestOtpSent(null)
      setGuestOtp('')
    } catch (requestError) {
      setError(
        requestError.response?.status === 409
          ? `${requestError.message} Check the latest times or choose another doctor.`
          : requestError.message
      )
      setSlots([])
    } finally {
      setWorkflowLoading(false)
    }
  }

  async function sendGuestOtp() {
    if (!proposal || workflowLoading) return

    setError('')
    setWorkflowLoading(true)

    try {
      const result = await chatbotService.sendGuestOtp({
        proposal_token: proposal.proposal_token,
        channel: guestChannel || '',
      })
      setGuestOtpSent(result)
    } catch (requestError) {
      setError(requestError.message)
    } finally {
      setWorkflowLoading(false)
    }
  }

  async function confirmBooking(event) {
    event?.preventDefault?.()
    if (!proposal || workflowLoading) return

    setError('')
    setWorkflowLoading(true)

    try {
      const appointment = patientMode
        ? await chatbotService.confirmBooking({
          proposal_token: proposal.proposal_token,
          confirmed: true,
        })
        : await chatbotService.confirmGuestBooking({
          proposal_token: proposal.proposal_token,
          otp: guestOtp.trim(),
          confirmed: true,
        })

      setMessages((current) => [
        ...current,
        {
          role: 'assistant',
          content: `Your appointment is booked with ${appointment.doctor_name} (${appointment.department_name}) on ${appointment.appointment_date} at ${appointment.start_time}. Booking number: ${appointment.booking_number}. Status: ${appointment.status}. Reference: ${appointment.reference_number}.`,
        },
      ])

      setProposal(null)
      setGuestOtpSent(null)
      setGuestOtp('')
      setBookingOpen(false)
      setSlots([])
      setSlot('')
    } catch (requestError) {
      setError(requestError.message)
    } finally {
      setWorkflowLoading(false)
    }
  }

  async function cancelProposal() {
    if (workflowLoading) return

    if (proposal) {
      setWorkflowLoading(true)

      try {
        if (patientMode) {
          await chatbotService.confirmBooking({
            proposal_token: proposal.proposal_token,
            confirmed: false,
          })
        } else {
          await chatbotService.confirmGuestBooking({
            proposal_token: proposal.proposal_token,
            confirmed: false,
          })
        }
      } catch (requestError) {
        setError(requestError.message)
      } finally {
        setWorkflowLoading(false)
      }
    }

    setProposal(null)
    setGuestOtpSent(null)
    setGuestOtp('')
    setSlots([])
    setSlot('')
    setBookingOpen(false)
  }

  if (patientMode && !inline) return null

  return (
    <div className={`chatbot-widget ${inline ? 'chatbot-inline' : ''}`}>

      {inline && !open && (
        <button
          className="chat-action patient-assistant-reopen"
          type="button"
          onClick={() => setOpen(true)}
        >
          <Bot size={16} /> Open appointment assistant
        </button>
      )}

      {open && (
        <section
          className="chatbot-panel"
          aria-label={patientMode ? 'Patient appointment assistant' : 'Public hospital assistant'}
        >
          <header className="chatbot-header">
            <span className="chatbot-mark"><Bot size={19} /></span>

            <span>
              <b>{patientMode ? 'Patient assistant' : 'Hospital assistant'}</b>
              <small>
                {patientMode ? 'Appointment help · signed in' : 'Hospital info & guest booking'}
              </small>
            </span>

            <button
              type="button"
              className="chatbot-close"
              onClick={() => setOpen(false)}
              aria-label="Close chatbot"
            >
              <X size={18} />
            </button>
          </header>

          <div className="chatbot-messages" aria-live="polite">

            {messages.map((item, index) => (
              <div
                className={`chat-message ${item.role}`}
                key={`${index}-${item.role}`}
              >
                {item.role === 'assistant' ? (
                  <div className="chat-markdown">
                    <ReactMarkdown
                      remarkPlugins={[remarkGfm]}
                      components={{
                        a: ({ node, ...props }) => (
                          <a {...props} target="_blank" rel="noopener noreferrer" />
                        ),
                      }}
                    >
                      {String(item.content ?? '')}
                    </ReactMarkdown>
                  </div>
                ) : (
                  <span>{item.content}</span>
                )}

                {item.provider && (
                  <small>
                    {item.provider === 'safety'
                      ? 'Safety response'
                      : item.provider === 'workflow'
                        ? 'Live scheduling'
                        : 'AI response'}
                  </small>
                )}
              </div>
            ))}

            {loading && (
              <div className="chat-message assistant typing">
                <LoaderCircle size={15} className="spin" />
                Thinking…
              </div>
            )}

            {!bookingOpen && (
              <button
                className="chat-action"
                type="button"
                onClick={startBooking}
                disabled={workflowLoading}
              >
                <CalendarDays size={15} /> {patientMode ? 'Find a doctor or book a visit' : 'Book an appointment'}
              </button>
            )}

            {bookingOpen && (
              <div className="chat-booking-card">

                <div className="chat-booking-title">
                  <CalendarDays size={15} />
                  <b>
                    {proposal
                      ? (patientMode ? 'Confirm your appointment' : 'Review & verify booking')
                      : 'Check appointment availability'}
                  </b>
                </div>

                {workflowLoading && !proposal && (
                  <div className="chat-loading">
                    <LoaderCircle size={15} className="spin" />
                    Loading doctors…
                  </div>
                )}

                {proposal ? (
                  patientMode ? (
                    <>
                      <p>Booking summary</p>
                      <p>
                        <b>Doctor:</b> {proposal.doctor_name}<br />
                        <b>Department:</b> {proposal.department_name}<br />
                        <b>Date and time:</b> {proposal.appointment_date}, {proposal.start_time}–{proposal.end_time}<br />
                        <b>Reason:</b> {reason}
                      </p>

                      <div className="chat-booking-actions">
                        <button
                          type="button"
                          className="button button-quiet"
                          onClick={cancelProposal}
                          disabled={workflowLoading}
                        >
                          Cancel
                        </button>

                        <button
                          type="button"
                          className="button button-primary"
                          onClick={confirmBooking}
                          disabled={workflowLoading}
                        >
                          {workflowLoading ? 'Booking…' : 'Confirm booking'}
                        </button>
                      </div>
                    </>
                  ) : (
                    <form onSubmit={confirmBooking} className="chat-booking-form">
                      <p>Booking summary</p>
                      <p>
                        <b>Doctor:</b> {proposal.doctor_name}<br />
                        <b>Department:</b> {proposal.department_name}<br />
                        <b>Date and time:</b> {proposal.appointment_date}, {proposal.start_time}–{proposal.end_time}<br />
                        <b>Patient:</b> {proposal.patient_name || proposal.guest_name}<br />
                        <b>Contact:</b> {[proposal.guest_email, proposal.guest_phone].filter(Boolean).join(' · ')}
                      </p>

                      {!guestOtpSent && proposal.available_channels?.length > 1 && (
                        <label>
                          Verify via
                          <select
                            value={guestChannel}
                            onChange={(event) => setGuestChannel(event.target.value)}
                          >
                            {proposal.available_channels.map((ch) => (
                              <option value={ch} key={ch}>
                                {ch === 'EMAIL' ? 'Email' : 'Mobile SMS'}
                              </option>
                            ))}
                          </select>
                        </label>
                      )}

                      {guestOtpSent ? (
                        <>
                          <p className="chat-otp-note">
                            {guestOtpSent.masked_destination
                              ? `Verification code sent to ${guestOtpSent.masked_destination}.`
                              : 'Enter the 6-digit verification code sent to your contact.'}
                          </p>

                          <label>
                            6-digit verification code (OTP)
                            <input
                              required
                              inputMode="numeric"
                              autoComplete="one-time-code"
                              maxLength="6"
                              pattern="\d{6}"
                              placeholder="Enter 6-digit code"
                              value={guestOtp}
                              onChange={(event) => setGuestOtp(event.target.value.replace(/\D/g, '').slice(0, 6))}
                            />
                          </label>

                          <div className="chat-booking-actions">
                            <button
                              type="button"
                              className="button button-quiet"
                              onClick={cancelProposal}
                              disabled={workflowLoading}
                            >
                              Cancel
                            </button>

                            <button
                              type="button"
                              className="button button-quiet"
                              onClick={sendGuestOtp}
                              disabled={workflowLoading}
                            >
                              Resend OTP
                            </button>

                            <button
                              type="submit"
                              className="button button-primary"
                              disabled={workflowLoading || guestOtp.trim().length !== 6}
                            >
                              {workflowLoading ? 'Verifying…' : 'Verify & Book'}
                            </button>
                          </div>
                        </>
                      ) : (
                        <div className="chat-booking-actions">
                          <button
                            type="button"
                            className="button button-quiet"
                            onClick={cancelProposal}
                            disabled={workflowLoading}
                          >
                            Cancel
                          </button>

                          <button
                            type="button"
                            className="button button-primary"
                            onClick={sendGuestOtp}
                            disabled={workflowLoading}
                          >
                            {workflowLoading ? 'Sending OTP…' : 'Confirm & Send OTP'}
                          </button>
                        </div>
                      )}
                    </form>
                  )
                ) : (
                  <form
                    onSubmit={slots.length && slot ? requestBooking : loadSlots}
                    className="chat-booking-form"
                  >
                    <label>
                      Department
                      <select
                        value={department}
                        onChange={(event) => {
                          setDepartment(event.target.value)
                          setDoctor('')
                          setSlots([])
                          setSlot('')
                        }}
                      >
                        <option value="">Any department</option>
                        {departments.map((entry) => (
                          <option value={entry.id} key={entry.id}>
                            {entry.name}
                          </option>
                        ))}
                      </select>
                    </label>

                    <label>
                      Doctor
                      <select
                        required
                        value={doctor}
                        onChange={(event) => {
                          setDoctor(event.target.value)
                          setSlots([])
                          setSlot('')
                        }}
                      >
                        <option value="">Choose a doctor</option>
                        {visibleDoctors.map((entry) => (
                          <option value={entry.id} key={entry.id}>
                            {entry.full_name} · {entry.specialization}
                          </option>
                        ))}
                      </select>
                    </label>

                    <label>
                      Date
                      <input
                        required
                        type="date"
                        min={todayLocal()}
                        value={date}
                        onChange={(event) => {
                          setDate(event.target.value)
                          setSlots([])
                          setSlot('')
                        }}
                      />
                    </label>

                    {slots.length > 0 && (
                      <label>
                        Available time
                        <select
                          required
                          value={slot}
                          onChange={(event) => setSlot(event.target.value)}
                        >
                          <option value="">Choose a time</option>
                          {slots.map((time) => (
                            <option value={time.start_time} key={time.start_time}>
                              {formatTime12Hour(time.start_time)} – {formatTime12Hour(time.end_time)}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}

                    {slots.length > 0 && !patientMode && (
                      <>
                        <label>
                          Patient name
                          <input
                            required
                            minLength="2"
                            maxLength="150"
                            placeholder="Your full name"
                            value={guestName}
                            onChange={(event) => setGuestName(event.target.value)}
                          />
                        </label>

                        <label>
                          Email address (or mobile below)
                          <input
                            type="email"
                            placeholder="name@example.com"
                            value={guestEmail}
                            onChange={(event) => setGuestEmail(event.target.value)}
                          />
                        </label>

                        <label>
                          Mobile number
                          <input
                            type="tel"
                            maxLength="20"
                            placeholder="e.g. +919876543210"
                            value={guestPhone}
                            onChange={(event) => setGuestPhone(event.target.value)}
                          />
                        </label>
                      </>
                    )}

                    {slots.length > 0 && (
                      <label>
                        {patientMode ? 'Short visit reason' : 'Short visit reason (optional)'}
                        <input
                          required={patientMode}
                          maxLength="255"
                          value={reason}
                          onChange={(event) => setReason(event.target.value)}
                        />
                      </label>
                    )}

                    {!patientMode && onNavigate && (
                      <div className="chat-guest-signin">
                        <span>Have a patient account?</span>
                        <button type="button" onClick={() => onNavigate('login')}>Sign in</button>
                      </div>
                    )}

                    <div className="chat-booking-actions">
                      <button
                        type="button"
                        className="button button-quiet"
                        onClick={cancelProposal}
                        disabled={workflowLoading}
                      >
                        Close
                      </button>

                      <button
                        type="submit"
                        className="button button-primary"
                        disabled={
                          workflowLoading ||
                          !doctor ||
                          !date ||
                          (slots.length > 0 && !slot) ||
                          (slots.length > 0 && !patientMode && (!guestName.trim() || (!guestEmail.trim() && !guestPhone.trim())))
                        }
                      >
                        {workflowLoading
                          ? 'Checking…'
                          : slots.length && slot
                            ? (patientMode ? 'Request booking' : 'Review booking')
                            : 'Check times'}
                      </button>
                    </div>
                  </form>
                )}
              </div>
            )}

            {error && (
              <div className="chat-error" role="alert">
                {error}
              </div>
            )}

            <div ref={endRef} />
          </div>

          <form className="chatbot-composer" onSubmit={send}>
            <input
              aria-label="Message chatbot"
              value={text}
              onChange={(event) => setText(event.target.value)}
              placeholder="Ask about the hospital…"
              maxLength="1200"
              disabled={loading}
            />

            <button
              className="chat-send"
              type="submit"
              disabled={!text.trim() || loading}
              aria-label="Send message"
            >
              <Send size={16} />
            </button>
          </form>

          <footer className="chatbot-notice">
            No diagnoses or medicine advice. Never share passwords or patient identifiers.
          </footer>
        </section>
      )}

      {!inline && (
        <button
          className={`chatbot-launch ${open ? 'opened' : ''}`}
          type="button"
          onClick={() => setOpen((current) => !current)}
          aria-label={open ? 'Close chatbot' : 'Open chatbot'}
        >
          {open ? <X size={21} /> : <><Bot size={21} /><span>Chat with us</span></>}
        </button>
      )}
    </div>
  )
}
