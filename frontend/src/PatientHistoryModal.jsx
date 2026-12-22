import { useEffect, useMemo, useState } from 'react'
import {
  AlertCircle,
  AlertTriangle,
  Building2,
  Calendar,
  CalendarDays,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  FileText,
  FlaskConical,
  Hash,
  History,
  Loader2,
  Mail,
  Phone,
  Pill,
  Stethoscope,
  User,
  UserCheck,
  UserPlus,
  X,
} from 'lucide-react'
import { formatDateReadable, formatTime12Hour } from './formatters.js'
import { Status } from './ui.jsx'
import './patient-history.css'

const NOT_PROVIDED = 'Not provided'

const formatValue = (value) => {
  if (value === null || value === undefined) return NOT_PROVIDED
  const trimmed = String(value).trim()
  return trimmed ? trimmed : NOT_PROVIDED
}

const formatGender = (value) => {
  if (!value) return NOT_PROVIDED
  const normalized = String(value).trim().toLowerCase()
  if (!normalized) return NOT_PROVIDED
  return normalized.charAt(0).toUpperCase() + normalized.slice(1).replace(/_/g, ' ')
}

const getInitials = (name) => {
  if (!name) return ''
  return String(name)
    .trim()
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0].toUpperCase())
    .join('')
}

const formatVisitDateTime = (visit) => {
  const dateLabel = visit.date ? formatDateReadable(visit.date) : 'Date not recorded'
  const startLabel = visit.time ? formatTime12Hour(visit.time) : ''
  const endLabel = visit.end_time ? formatTime12Hour(visit.end_time) : ''
  if (startLabel && endLabel) return `${dateLabel} · ${startLabel} – ${endLabel}`
  if (startLabel) return `${dateLabel} · ${startLabel}`
  return dateLabel
}

export default function PatientHistoryModal({ data, onClose }) {
  const [expandedRefs, setExpandedRefs] = useState({})

  useEffect(() => {
    const handleKeyDown = (event) => {
      if (event.key === 'Escape') onClose()
    }
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    window.addEventListener('keydown', handleKeyDown)
    return () => {
      document.body.style.overflow = previousOverflow
      window.removeEventListener('keydown', handleKeyDown)
    }
  }, [onClose])

  const orderedVisits = useMemo(() => {
    if (!Array.isArray(data?.visits)) return []
    return [...data.visits].sort((a, b) => {
      const keyA = `${a.date || ''} ${a.time || ''} ${String(a.booking_number ?? '').padStart(6, '0')}`
      const keyB = `${b.date || ''} ${b.time || ''} ${String(b.booking_number ?? '').padStart(6, '0')}`
      return keyB.localeCompare(keyA)
    })
  }, [data?.visits])

  const patient = data?.patient || null
  const isDeletedPatient = Boolean(patient?.is_deleted)
  const patientName = data?.loading
    ? 'Loading patient…'
    : data?.error
      ? 'Patient History'
      : isDeletedPatient
        ? 'Deleted Patient'
        : formatValue(patient?.full_name) !== NOT_PROVIDED
          ? patient.full_name
          : 'Patient'

  const initials = isDeletedPatient ? '' : getInitials(patient?.full_name)
  const isReturning =
    data?.visit_type === 'RETURNING PATIENT' || (data?.completed_visit_count ?? 0) > 0
  const mostRecentVisitDate =
    data?.most_recent_visit_date || (orderedVisits.length > 0 ? orderedVisits[0].date : null)
  const hasRecordedAllergies = Boolean(
    patient?.allergies &&
      patient.allergies.trim() &&
      patient.allergies.trim().toLowerCase() !== 'none recorded'
  )

  const toggleVisit = (key) => {
    setExpandedRefs((prev) => ({ ...prev, [key]: !prev[key] }))
  }

  return (
    <div
      className="modal-backdrop phm-backdrop"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <section
        className="phm-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="phm-patient-name"
      >
        <header className="phm-header">
          <div className="phm-header-profile">
            <div className="phm-avatar" aria-hidden="true">
              {initials || <User size={22} />}
            </div>
            <div className="phm-header-text">
              <div className="phm-eyebrow-row">
                <span className="phm-eyebrow">PATIENT VISIT HISTORY</span>
                {isDeletedPatient && (
                  <span className="phm-deleted-badge">Deleted Account · Historical Record</span>
                )}
              </div>
              <h2 id="phm-patient-name" className="phm-title">
                {patientName}
              </h2>
              {!data?.loading && !data?.error && patient?.registration_number && (
                <span className="phm-header-sub">
                  Reg. No: <b>{patient.registration_number}</b>
                </span>
              )}
            </div>
          </div>
          <button
            type="button"
            className="phm-close"
            onClick={onClose}
            aria-label="Close patient visit history"
          >
            <X size={20} />
          </button>
        </header>

        <div className="phm-body">
          {data?.loading ? (
            <div className="phm-state">
              <Loader2 size={28} className="phm-spinner" />
              <b>Loading patient history…</b>
              <small>Retrieving verified patient details and previous visits.</small>
            </div>
          ) : data?.error ? (
            <div className="phm-error" role="alert">
              <AlertCircle size={20} />
              <div>
                <b>Unable to load patient history</b>
                <p>{data.error}</p>
              </div>
            </div>
          ) : (
            <>
              <section className="phm-section" aria-labelledby="phm-info-heading">
                <div className="phm-section-head">
                  <h3 id="phm-info-heading">Patient Information</h3>
                </div>
                <div className="phm-info-grid">
                  <InfoCard
                    icon={<Hash size={15} />}
                    label="Registration Number"
                    value={formatValue(patient?.registration_number)}
                    mono
                  />
                  <InfoCard
                    icon={<Calendar size={15} />}
                    label="Age"
                    value={
                      patient?.age !== null && patient?.age !== undefined
                        ? `${patient.age} ${patient.age === 1 ? 'year' : 'years'}`
                        : NOT_PROVIDED
                    }
                  />
                  <InfoCard
                    icon={<User size={15} />}
                    label="Gender"
                    value={formatGender(patient?.gender)}
                  />
                  <InfoCard
                    icon={<Phone size={15} />}
                    label="Phone Number"
                    value={formatValue(patient?.phone)}
                  />
                  <InfoCard
                    icon={<Mail size={15} />}
                    label="Email Address"
                    value={formatValue(patient?.email)}
                    wide
                  />
                  <InfoCard
                    icon={<AlertTriangle size={15} />}
                    label="Allergies"
                    value={formatValue(patient?.allergies)}
                    tone={hasRecordedAllergies ? 'warning' : 'neutral'}
                    wide={false}
                  />
                </div>
              </section>

              <section className="phm-summary" aria-labelledby="phm-summary-heading">
                <div className="phm-summary-top">
                  <div>
                    <span className="phm-summary-eyebrow" id="phm-summary-heading">
                      Visit Summary
                    </span>
                    <div className={`phm-patient-badge ${isReturning ? 'returning' : 'first-time'}`}>
                      {isReturning ? <UserCheck size={14} /> : <UserPlus size={14} />}
                      <span>{isReturning ? 'Returning Patient' : 'First-time Patient'}</span>
                    </div>
                  </div>
                </div>

                <div className="phm-summary-grid">
                  <div className="phm-summary-stat">
                    <span className="phm-summary-icon blue">
                      <CheckCircle2 size={16} />
                    </span>
                    <div>
                      <small>Completed Visits</small>
                      <strong>{data?.completed_visit_count ?? orderedVisits.length}</strong>
                    </div>
                  </div>

                  {data?.total_appointment_count !== null &&
                    data?.total_appointment_count !== undefined && (
                      <div className="phm-summary-stat">
                        <span className="phm-summary-icon sky">
                          <CalendarDays size={16} />
                        </span>
                        <div>
                          <small>Total Appointments</small>
                          <strong>{data.total_appointment_count}</strong>
                        </div>
                      </div>
                    )}

                  {mostRecentVisitDate && (
                    <div className="phm-summary-stat">
                      <span className="phm-summary-icon teal">
                        <Clock size={16} />
                      </span>
                      <div>
                        <small>Most Recent Visit</small>
                        <strong className="phm-date-val">
                          {formatDateReadable(mostRecentVisitDate)}
                        </strong>
                      </div>
                    </div>
                  )}

                  {data?.first_completed_visit_date && (
                    <div className="phm-summary-stat">
                      <span className="phm-summary-icon slate">
                        <History size={16} />
                      </span>
                      <div>
                        <small>First Completed Visit</small>
                        <strong className="phm-date-val">
                          {formatDateReadable(data.first_completed_visit_date)}
                        </strong>
                      </div>
                    </div>
                  )}
                </div>
              </section>

              <section className="phm-section" aria-labelledby="phm-timeline-heading">
                <div className="phm-section-head">
                  <h3 id="phm-timeline-heading">Visit History Timeline</h3>
                  <span className="phm-count-pill">
                    {orderedVisits.length}{' '}
                    {orderedVisits.length === 1 ? 'visit' : 'visits'}
                  </span>
                </div>

                {orderedVisits.length === 0 ? (
                  <div className="phm-empty">
                    <span className="phm-empty-icon">
                      <History size={22} />
                    </span>
                    <b>No previous completed visits</b>
                    <small>
                      Completed consultations and prescriptions for this patient will appear here.
                    </small>
                  </div>
                ) : (
                  <ol className="phm-timeline">
                    {orderedVisits.map((visit, index) => {
                      const visitKey = visit.appointment_reference || `visit-${index}`
                      const isExpanded = Boolean(expandedRefs[visitKey])
                      const medicines = Array.isArray(visit.medicines) ? visit.medicines : []
                      const labTests = Array.isArray(visit.laboratory_tests)
                        ? visit.laboratory_tests
                        : []
                      const hasPrescription =
                        visit.has_prescription ??
                        Boolean(
                          visit.diagnosis ||
                            medicines.length > 0 ||
                            labTests.length > 0 ||
                            visit.follow_up_date ||
                            visit.clinical_notes ||
                            visit.doctor_advice
                        )
                      const hasExtraDetails = Boolean(
                        visit.reason_for_visit ||
                          visit.clinical_observations ||
                          visit.clinical_notes ||
                          visit.doctor_advice ||
                          medicines.length > 0 ||
                          labTests.length > 0 ||
                          visit.follow_up_date ||
                          visit.follow_up_instructions
                      )

                      return (
                        <li className="phm-timeline-item" key={visitKey}>
                          <span className="phm-timeline-dot" aria-hidden="true" />
                          <article className={`phm-visit-card ${isExpanded ? 'is-expanded' : ''}`}>
                            <div className="phm-visit-top">
                              <div className="phm-visit-datetime">
                                <Clock size={14} />
                                <span>{formatVisitDateTime(visit)}</span>
                              </div>
                              <div className="phm-visit-badges">
                                <Status value={visit.status || 'COMPLETED'} />
                                <span
                                  className={`phm-rx-badge ${hasPrescription ? 'available' : 'none'}`}
                                >
                                  <FileText size={12} />
                                  {hasPrescription ? 'Prescription available' : 'No prescription'}
                                </span>
                              </div>
                            </div>

                            <div className="phm-visit-meta">
                              <span className="phm-meta-item">
                                <Stethoscope size={14} />
                                <b>{formatValue(visit.doctor_name)}</b>
                              </span>
                              <span className="phm-meta-item">
                                <Building2 size={14} />
                                <span>{formatValue(visit.department_name)}</span>
                              </span>
                              <span className="phm-meta-ref">
                                Booking #{visit.booking_number ?? '—'} ·{' '}
                                <span className="ref-code">
                                  {visit.appointment_reference || '—'}
                                </span>
                              </span>
                            </div>

                            <div className="phm-diagnosis">
                              <span className="phm-diagnosis-label">Diagnosis / Summary</span>
                              <p>{visit.diagnosis?.trim() || 'No diagnosis recorded'}</p>
                            </div>

                            <div className="phm-visit-footer">
                              <button
                                type="button"
                                className="phm-expand-btn"
                                onClick={() => toggleVisit(visitKey)}
                                aria-expanded={isExpanded}
                              >
                                <span>{isExpanded ? 'Hide visit details' : 'View visit details'}</span>
                                {isExpanded ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
                              </button>
                            </div>

                            {isExpanded && (
                              <div className="phm-visit-details">
                                {!hasExtraDetails ? (
                                  <p className="phm-no-details">
                                    No additional clinical notes, prescriptions, or laboratory tests
                                    were recorded for this visit.
                                  </p>
                                ) : (
                                  <>
                                    {visit.reason_for_visit && (
                                      <DetailBlock
                                        label="Reason for Visit"
                                        text={visit.reason_for_visit}
                                      />
                                    )}
                                    {visit.clinical_observations && (
                                      <DetailBlock
                                        label="Clinical Observations"
                                        text={visit.clinical_observations}
                                      />
                                    )}
                                    {visit.clinical_notes && (
                                      <DetailBlock
                                        label="Doctor Notes"
                                        text={visit.clinical_notes}
                                      />
                                    )}
                                    {visit.doctor_advice && (
                                      <DetailBlock
                                        label="Doctor Advice"
                                        text={visit.doctor_advice}
                                      />
                                    )}

                                    {medicines.length > 0 && (
                                      <div className="phm-detail-block">
                                        <span className="phm-detail-heading">
                                          <Pill size={13} />
                                          Prescribed Medicines ({medicines.length})
                                        </span>
                                        <ul className="phm-med-list">
                                          {medicines.map((medicine, medIndex) => (
                                            <li key={medIndex} className="phm-med-item">
                                              <div className="phm-med-main">
                                                <b>{medicine.name || 'Unnamed medicine'}</b>
                                                <span className="phm-med-meta">
                                                  {[
                                                    medicine.dosage,
                                                    medicine.frequency,
                                                    medicine.duration_days
                                                      ? `${medicine.duration_days} ${
                                                          medicine.duration_days === 1
                                                            ? 'day'
                                                            : 'days'
                                                        }`
                                                      : '',
                                                  ]
                                                    .filter(Boolean)
                                                    .join(' · ')}
                                                </span>
                                              </div>
                                              {medicine.instructions && (
                                                <small>{medicine.instructions}</small>
                                              )}
                                            </li>
                                          ))}
                                        </ul>
                                      </div>
                                    )}

                                    {labTests.length > 0 && (
                                      <div className="phm-detail-block">
                                        <span className="phm-detail-heading">
                                          <FlaskConical size={13} />
                                          Laboratory Tests ({labTests.length})
                                        </span>
                                        <ul className="phm-lab-list">
                                          {labTests.map((test, testIndex) => (
                                            <li key={testIndex} className="phm-lab-item">
                                              <div>
                                                <b>{test.name || 'Laboratory test'}</b>
                                                {test.recommended_date && (
                                                  <small>
                                                    Recommended:{' '}
                                                    {formatDateReadable(test.recommended_date)}
                                                  </small>
                                                )}
                                              </div>
                                              {test.status && <Status value={test.status} />}
                                            </li>
                                          ))}
                                        </ul>
                                      </div>
                                    )}

                                    {(visit.follow_up_date || visit.follow_up_instructions) && (
                                      <div className="phm-followup-box">
                                        <span className="phm-detail-heading">
                                          <CalendarDays size={13} />
                                          Follow-up Plan
                                        </span>
                                        {visit.follow_up_date && (
                                          <p className="phm-followup-date">
                                            Scheduled for{' '}
                                            <b>{formatDateReadable(visit.follow_up_date)}</b>
                                          </p>
                                        )}
                                        {visit.follow_up_instructions && (
                                          <p className="phm-followup-note">
                                            {visit.follow_up_instructions}
                                          </p>
                                        )}
                                      </div>
                                    )}
                                  </>
                                )}
                              </div>
                            )}
                          </article>
                        </li>
                      )
                    })}
                  </ol>
                )}
              </section>
            </>
          )}
        </div>
      </section>
    </div>
  )
}

function InfoCard({ icon, label, value, mono = false, wide = false, tone = 'neutral' }) {
  const isMissing = value === NOT_PROVIDED
  return (
    <div
      className={`phm-info-card${wide ? ' is-wide' : ''}${
        tone === 'warning' ? ' is-warning' : ''
      }`}
    >
      <span className="phm-info-icon" aria-hidden="true">
        {icon}
      </span>
      <div className="phm-info-content">
        <span className="phm-info-label">{label}</span>
        <span
          className={`phm-info-value${mono ? ' is-mono' : ''}${isMissing ? ' is-missing' : ''}`}
          title={value}
        >
          {value}
        </span>
      </div>
    </div>
  )
}

function DetailBlock({ label, text }) {
  return (
    <div className="phm-detail-block">
      <span className="phm-detail-heading">{label}</span>
      <p className="phm-detail-text">{text}</p>
    </div>
  )
}
