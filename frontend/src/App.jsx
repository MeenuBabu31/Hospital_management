import { Fragment, useCallback, useEffect, useMemo, useState } from 'react'
import { Activity, CalendarDays, CheckCircle2, ChevronDown, CircleUserRound, ClipboardList, FileText, HeartPulse, LogOut, Mail, Menu, Pill, ShieldCheck, Stethoscope, Users, X } from 'lucide-react'
import { api, results, tokens } from './api.js'
import { appointmentService, authService, departmentService, doctorService, healthService, notificationService, opPaymentService, patientService, pharmacyService, prescriptionService, profileService, rbacService, reportService, staffService } from './services.js'
import AuthFlow from './AuthScreen.jsx'
import Chatbot from './Chatbot.jsx'
import DoctorScheduleManager from './DoctorSchedule.jsx'
import DoctorRounds from './DoctorRounds.jsx'
import PatientHistoryModal from './PatientHistoryModal.jsx'
import UserManagement from './UserManagement.jsx'
import PasswordInput from './PasswordInput.jsx'
import { DataTable, Empty, ErrorPanel, Field, PageHeading, Status } from './ui.jsx'
import './workflow.css'
import './account-controls.css'
import PublicHome from './PublicHome.jsx'
import GuestAppointmentTracking from './GuestAppointmentTracking.jsx'
import { formatDateReadable, formatTime12Hour } from './formatters.js'
const dateToday = () => { const now = new Date(); return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}` }
const moneyless = (value) => value ?? '—'

function App() {
  const [user, setUser] = useState(null)
  const [booting, setBooting] = useState(true)
  const [page, setPage] = useState('overview')
  const [authMode, setAuthMode] = useState('login')
  const [publicPage, setPublicPage] = useState('home')
  const [toast, setToast] = useState('')
  const [authNotice, setAuthNotice] = useState('')
  const [mobileNav, setMobileNav] = useState(false)
  const [apiOnline, setApiOnline] = useState(null)

  const signOut = useCallback(async () => {
    try { if (tokens.refresh) await authService.logout(tokens.refresh) } catch { /* token may already have expired */ }
    tokens.clear(); setUser(null); setPage('overview')
  }, [])

  const loadCurrentUser = useCallback(async () => {
    if (!tokens.access) { setBooting(false); return }
    try { setUser(await authService.me()) } catch { tokens.clear(); setUser(null) }
    finally { setBooting(false) }
  }, [])

  useEffect(() => { loadCurrentUser() }, [loadCurrentUser])
  useEffect(() => {
    let active = true
    const checkHealth = () => healthService.check().then(() => { if (active) setApiOnline(true) }).catch(() => { if (active) setApiOnline(false) })
    checkHealth()
    const timer = setInterval(checkHealth, 30000)
    return () => { active = false; clearInterval(timer) }
  }, [])
  useEffect(() => {
    const expire = () => { tokens.clear(); setUser(null); setAuthMode('login') }
    window.addEventListener('medicare:session-expired', expire)
    return () => window.removeEventListener('medicare:session-expired', expire)
  }, [])
  useEffect(() => {
    if (!toast) return
    const id = setTimeout(() => setToast(''), 3800)
    return () => clearTimeout(id)
  }, [toast])

  const onLogin = (data) => { tokens.save(data.access, data.refresh); setUser(data.user); setPage('overview'); setAuthNotice('') }
  if (booting) return <div className="loading-screen"><span className="brand-mark"><HeartPulse /></span><p>Connecting to MediCare…</p></div>
  if (!user) {
  if (['login', 'register', 'verify', 'forgot', 'forgot-verify', 'reset'].includes(publicPage)) {
    const mode = publicPage

    return (
      <>
        <div className="auth-back-home">
          <button onClick={() => setPublicPage('home')}>
            ← Back to MediCare Home
          </button>
        </div>

        <AuthFlow
          mode={mode}
          setMode={(nextMode) => {
            setAuthMode(nextMode)
            setPublicPage(nextMode)
          }}
          onLogin={onLogin}
          notice={authNotice}
        />

        <Chatbot onNavigate={(destination) => { setPublicPage(destination); setAuthMode(destination) }} />
      </>
    )
  }

  if (publicPage === 'doctors') {
    return (
      <>
        <div className="auth-back-home">
          <button onClick={() => setPublicPage('home')}>
            ← Back to MediCare Home
          </button>
        </div>

        <PublicDoctors />

        <Chatbot onNavigate={(destination) => { setPublicPage(destination); setAuthMode(destination) }} />
      </>
    )
  }

  if (publicPage === 'track-appointment') {
    return <>
      <GuestAppointmentTracking onBack={() => setPublicPage('home')} />
      <Chatbot onNavigate={(destination) => { setPublicPage(destination); setAuthMode(destination) }} />
    </>
  }

  return (
    <>
      <PublicHome
        onNavigate={(nextPage) => {
          setPublicPage(nextPage)

          if (nextPage === 'login' || nextPage === 'register') {
            setAuthMode(nextPage)
          }
        }}
      />

      <Chatbot onNavigate={(destination) => { setPublicPage(destination); setAuthMode(destination) }} />
    </>
  )
}
  const role = user.primary_role
  const items = navFor(role, user.permissions || [])
  const active = items.find((item) => item.id === page) || items[0]
  const choosePage = (id) => { setPage(id); setMobileNav(false) }

  return <div className="app-shell">
    <aside className={`sidebar ${mobileNav ? 'sidebar-open' : ''}`}>
      <div className="brand"><span className="brand-mark"><HeartPulse size={21} /></span><span>MediCare<small>HOSPITAL PORTAL</small></span><button className="icon-button nav-close" onClick={() => setMobileNav(false)} aria-label="Close navigation"><X size={19} /></button></div>
      <div className="nav-caption">{role === 'ADMIN' ? 'ADMIN DASHBOARD' : 'WORKSPACE'}</div>
      <nav>{items.map((item, index) => <Fragment key={item.id}>{role === 'ADMIN' && (index === 0 || item.section !== items[index - 1].section) && <div className="nav-section-label">{item.section}</div>}<button className={`nav-item ${page === item.id ? 'selected' : ''}`} onClick={() => choosePage(item.id)}><item.icon size={18} /><span>{item.label}</span>{item.id === 'notifications' && <span className="nav-dot" />}</button></Fragment>)}</nav>
      <div className="sidebar-bottom"><div className="help-card"><div className="help-icon"><ShieldCheck size={18} /></div><strong>Your data is protected</strong><span>Access follows your assigned hospital permissions.</span></div><span className="version">MEDICARE · API V1</span></div>
    </aside>
    {mobileNav && <button className="scrim" onClick={() => setMobileNav(false)} aria-label="Close navigation" />}
    <main className="main-area">
      <header className="topbar"><button className="icon-button mobile-menu" onClick={() => setMobileNav(true)} aria-label="Open navigation"><Menu size={20} /></button><div className="crumb">Workspace <span>/</span> <b>{active?.label || 'Overview'}</b></div><div className="top-actions"><span className={`live-status ${apiOnline === false ? 'offline' : ''}`}><i />{apiOnline === null ? 'Checking API' : apiOnline ? 'API online' : 'API unavailable'}</span><div className="profile-menu">{user.profile_picture ? <img className="avatar avatar-image" src={mediaUrl(user.profile_picture)} alt="Profile" /> : <span className="avatar">{initials(user.full_name)}</span>}<span className="profile-text"><b>{user.full_name}</b><small>{roleLabel(role, user.staff_subtype)}</small></span><button className="logout-button" onClick={signOut} title="Sign out" aria-label="Sign out"><LogOut size={19} /><span>Sign out</span></button></div></div></header>
      <div className="page-content"><PageContent page={page} user={user} onToast={setToast} onUser={setUser} onNavigate={choosePage} onPasswordChanged={() => { tokens.clear(); setUser(null); setAuthNotice('Password changed successfully. Sign in with your new password.'); setPublicPage('login') }} /></div>
    </main>
    {toast && <div className="toast" role="status"><span className="toast-check">✓</span>{toast}</div>}
    <Chatbot user={user} />
  </div>
}

function navFor(role, permissions) {
  const all = [{ id: 'overview', label: role === 'ADMIN' ? 'Dashboard' : 'Overview', icon: Activity }]
  const can = (...codes) => codes.some((code) => permissions.includes(code))
  if (can('appointment.view_own', 'appointment.view_assigned', 'appointment.view_all', 'appointment.book_own', 'appointment.manage_all')) all.push({ id: 'appointments', label: role === 'PATIENT' || role === 'DOCTOR' ? 'My appointments' : 'Appointments', icon: CalendarDays })
  if (role === 'PATIENT' && can('doctor.view_public', 'appointment.book_own')) all.push({ id: 'doctors', label: 'Find a doctor', icon: Stethoscope })
  if ((role === 'ADMIN' && can('doctor.view', 'doctor.manage')) || (role === 'DOCTOR' && can('doctor.schedule.manage_own'))) all.push({ id: 'doctors', label: 'Doctors', icon: Stethoscope })
  if (['ADMIN', 'DOCTOR', 'PATIENT', 'STAFF'].includes(role)) all.push({ id: 'profile', label: 'My Profile', icon: CircleUserRound })
  if (role === 'ADMIN' && can('patient.view_all', 'patient.manage')) all.push({ id: 'patients', label: 'Patients', icon: Users })
  if (role === 'ADMIN' && can('user.view')) all.push({ id: 'users', label: 'User management', icon: Users })
  if (role === 'ADMIN' && can('doctor.leave.review')) all.push({ id: 'admin-leaves', label: 'Leave management', icon: ClipboardList })
  if (role === 'ADMIN' && can('department.view', 'department.manage')) all.push({ id: 'departments', label: 'Departments', icon: HeartPulse })
  if (role === 'ADMIN' && can('report.view_daily')) all.push({ id: 'reports', label: 'Daily reports', icon: FileText })
  if (role === 'PATIENT' && can('prescription.view_own') || role === 'DOCTOR' && can('prescription.view_own', 'prescription.create_assigned', 'prescription.view_all')) all.push({ id: 'prescriptions', label: 'Prescriptions', icon: FileText })
  if (role === 'DOCTOR' && can('doctor.schedule.manage_own')) all.push({ id: 'schedule', label: 'Consultation Schedule', icon: ClipboardList })
  if (role === 'DOCTOR' && can('doctor.rounds.manage_own') || role === 'ADMIN' && can('doctor.rounds.manage_all')) all.push({ id: 'rounds', label: 'Rounds schedule', icon: CalendarDays })
  if (role === 'DOCTOR' && can('doctor.leave.apply', 'doctor.leave.review')) all.push({ id: 'leave', label: 'Leave requests', icon: Activity })
  if (role === 'STAFF' && can('staff.task.view_own', 'staff.task.assign')) all.push({ id: 'tasks', label: 'Assigned tasks', icon: ClipboardList })
  if (can('notification.view_own')) all.push({ id: 'notifications', label: 'Notifications', icon: ClipboardList })
  if (can('pharmacy.dashboard.view', 'pharmacy.medicine.manage', 'pharmacy.alerts.view')) all.push({ id: 'pharmacy', label: 'Pharmacy', icon: Pill })
  if (role === 'ADMIN' && can('rbac.view_assignments')) all.push({ id: 'roles', label: 'Roles & Permissions', icon: ShieldCheck })
  if (role !== 'ADMIN' && permissions.includes('rbac.view_catalog')) all.push({ id: 'rbac', label: 'Access control', icon: ShieldCheck })
  if (role === 'ADMIN') {
    const section = (id) => id === 'overview' ? 'Dashboard' : id === 'users' ? 'User Management' : id === 'roles' ? 'Roles & Permissions' : id === 'departments' ? 'Departments' : id === 'reports' ? 'Reports' : 'Other existing admin features'
    const order = { Dashboard: 0, 'User Management': 1, 'Roles & Permissions': 2, Departments: 3, Reports: 4, 'Other existing admin features': 5 }
    return all.map((item) => ({ ...item, section: section(item.id) })).sort((a, b) => order[a.section] - order[b.section])
  }
  return all
}

function PageContent({ page, user, onToast, onUser, onNavigate, onPasswordChanged }) {
  if (!navFor(user.primary_role, user.permissions || []).some((item) => item.id === page)) return <ErrorPanel message="Your account does not have permission to open this section." />
  if (page === 'overview' && user.primary_role === 'DOCTOR') return <DoctorDashboard user={user} onToast={onToast} onNavigate={onNavigate} />
  if (page === 'overview') return <Overview user={user} onToast={onToast} />
  if (page === 'appointments') return <Appointments user={user} onToast={onToast} />
  if (page === 'doctors') return <Doctors user={user} onToast={onToast} />
  if (page === 'profile') return <Profile user={user} onUser={onUser} onToast={onToast} onPasswordChanged={onPasswordChanged} />
  if (page === 'patients') return <Patients onToast={onToast} />
  if (page === 'users') return <UserManagement user={user} onToast={onToast} />
  if (page === 'roles') return <RolesPermissions onToast={onToast} />
  if (page === 'departments') return <Departments onToast={onToast} />
  if (page === 'reports') return <><Reports onToast={onToast} /><OPPaymentReports onToast={onToast} /></>
  if (page === 'prescriptions') return <Prescriptions user={user} onToast={onToast} />
  if (page === 'notifications') return <Notifications onToast={onToast} />
  if (page === 'pharmacy') return <Pharmacy user={user} onToast={onToast} />
  if (page === 'tasks') return <Tasks onToast={onToast} />
  if (page === 'schedule') return <DoctorScheduleManager onToast={onToast} />
  if (page === 'rounds') return <DoctorRounds user={user} onToast={onToast} />
  if (page === 'admin-leaves') return <AdminLeaveManagement onToast={onToast} />
  if (page === 'leave') return <DoctorLeave onToast={onToast} />
  if (page === 'rbac') return <Rbac />
  return <Overview user={user} onToast={onToast} />
}

function LegacyAuthScreen({ mode, setMode, onLogin }) {
  const [form, setForm] = useState({ identifier: '', password: '', email: '', full_name: '', otp: '' })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const login = mode === 'login'
  const verify = mode === 'verify'
  async function submit(event) {
    event.preventDefault(); setBusy(true); setError(''); setSuccess('')
    try {
      if (login) onLogin(await authService.login({ identifier: form.identifier, password: form.password }))
      else if (verify) {
        const result = await authService.verifyEmail({ email: form.email, otp: form.otp })
        setSuccess(`Email verified. Your registration number is ${result.registration_number || 'available after sign in'}.`)
        setMode('login')
      } else {
        await authService.register({ full_name: form.full_name, email: form.email, password: form.password })
        setMode('verify')
        setSuccess('Registration created. Enter the verification code sent to your email.')
      }
    } catch (e) { setError(e.message) } finally { setBusy(false) }
  }
  return <div className="auth-layout"><section className="auth-story"><div className="brand brand-light"><span className="brand-mark"><HeartPulse size={21} /></span><span>MediCare<small>HOSPITAL PORTAL</small></span></div><div className="story-copy"><span className="eyebrow">CARE, CONNECTED</span><h1>Better care starts with a clearer picture.</h1><p>Appointments, care teams and hospital services in one secure place.</p><div className="story-points"><span><i>✓</i> Connected hospital services</span><span><i>✓</i> Secure access to your records</span><span><i>✓</i> Support for every care team</span></div></div><div className="story-footer">A more connected way to manage care.</div></section><section className="auth-panel"><div className="auth-card"><div className="mobile-auth-brand"><span className="brand-mark"><HeartPulse size={19} /></span>MediCare</div><span className="eyebrow">{login ? 'WELCOME BACK' : 'PATIENT REGISTRATION'}</span><h2>{login ? 'Sign in to your account' : 'Create your patient account'}</h2><p className="muted">{login ? 'Use your email or patient registration number.' : 'We’ll send a verification code to your email.'}</p><form onSubmit={submit} className="form-stack">{!login && <Field label="Full name"><input required value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} placeholder="Your full name" /></Field>}<Field label={login ? 'Email or registration number' : 'Email address'}><input required type={login ? 'text' : 'email'} value={login ? form.identifier : form.email} onChange={(e) => setForm({ ...form, [login ? 'identifier' : 'email']: e.target.value })} placeholder={login ? 'you@example.com or MRN' : 'you@example.com'} /></Field><Field label="Password"><input required type="password" minLength="8" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} placeholder="Enter your password" /></Field>{error && <div className={error.startsWith('Account created') ? 'inline-success' : 'inline-error'}>{error}</div>}<button className="button button-primary auth-submit" disabled={busy}>{busy ? 'Please wait…' : login ? 'Sign in' : 'Create account'}<span>→</span></button></form><div className="auth-switch">{login ? 'New to MediCare?' : 'Already registered?'} <button onClick={() => { setMode(login ? 'register' : 'login'); setError('') }}>{login ? 'Create an account' : 'Sign in'}</button></div><p className="privacy-note"><ShieldCheck size={15} /> Your health information stays protected.</p></div><div className="auth-copyright">© 2026 MediCare Hospital Management</div></section></div>
}

const DOCTOR_WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
const localDateString = dateToday
const formatClock = (value) => {
  if (!value) return ''
  const [hour, minute] = value.split(':').map(Number)
  return new Date(2000, 0, 1, hour, minute).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
}
const formatCheckInTime = (value) => value ? new Date(value).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) : '—'
const doctorName = (value) => `Dr. ${(value || '').replace(/^\s*dr\.?\s*/i, '').trim()}`
const formatDayDate = (value) => value ? new Date(`${value}T12:00:00`).toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' }) : '—'

function DoctorDashboard({ user, onToast, onNavigate }) {
  const [dashboard, setDashboard] = useState(null)
  const [profile, setProfile] = useState(null)
  const [schedules, setSchedules] = useState([])
  const [rounds, setRounds] = useState([])
  const [appointments, setAppointments] = useState([])
  const [departments, setDepartments] = useState([])
  const [corrections, setCorrections] = useState([])
  const [recentPatients, setRecentPatients] = useState([])
  const [patientHistory, setPatientHistory] = useState(null)
  const [prescriptionAppointment, setPrescriptionAppointment] = useState(null)
  const [department, setDepartment] = useState('')
  const [reason, setReason] = useState('')
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const today = localDateString()
  const canUpdateAppointments = user.permissions?.includes('appointment.update_status_assigned')
  const canViewAppointments = user.permissions?.some((code) => ['appointment.view_assigned', 'appointment.view_all'].includes(code))
  const canPrescribe = user.permissions?.includes('prescription.create_assigned')

  useEffect(() => {
    let active = true
    async function load() {
      setLoading(true); setError('')
      const tomorrow = new Date(); tomorrow.setDate(tomorrow.getDate() + 1)
      const tomorrowKey = `${tomorrow.getFullYear()}-${String(tomorrow.getMonth() + 1).padStart(2, '0')}-${String(tomorrow.getDate()).padStart(2, '0')}`
      const [summaryResult, profileResult, scheduleResult, todayResult, upcomingResult, recentResult, departmentsResult, correctionResult] = await Promise.allSettled([
        doctorService.dashboard(), doctorService.onboarding(), doctorService.ownSchedules(),
        appointmentService.list({ appointment_date: today }),
        appointmentService.list({ date_from: tomorrowKey }),
        appointmentService.list({ status: 'COMPLETED', date_to: today }),
        departmentService.publicList(), doctorService.ownDepartmentCorrections(),
      ])
      if (!active) return
      const failed = [summaryResult, profileResult, scheduleResult, todayResult, upcomingResult, recentResult, departmentsResult, correctionResult].find((result) => result.status === 'rejected')
      if (failed) setError(failed.reason?.message || 'Some dashboard information could not be loaded.')
      if (summaryResult.status === 'fulfilled') setDashboard(summaryResult.value)
      if (profileResult.status === 'fulfilled') setProfile(profileResult.value)
      if (profileResult.status === 'fulfilled') setRounds(profileResult.value.rounds_schedule || [])
      if (scheduleResult.status === 'fulfilled') setSchedules(results(scheduleResult.value))
      if (todayResult.status === 'fulfilled' && upcomingResult.status === 'fulfilled' && recentResult.status === 'fulfilled') {
        const allRows = [...results(todayResult.value), ...results(upcomingResult.value), ...results(recentResult.value)]
        const items = [...new Map(allRows.map((item) => [item.id, item])).values()]
        setAppointments(items)
        const completed = results(recentResult.value).filter((item) => !item.is_guest)
          .sort((a, b) => `${b.appointment_date} ${b.start_time}`.localeCompare(`${a.appointment_date} ${a.start_time}`)).slice(0, 5)
        const histories = await Promise.allSettled(completed.map((item) => appointmentService.patientHistory(item.id)))
        if (!active) return
        const uniquePatients = new Map()
        histories.forEach((history, index) => {
          const patientId = completed[index].patient
          if (history.status === 'fulfilled' && patientId && !uniquePatients.has(patientId)) uniquePatients.set(patientId, {
            patient: history.value.patient,
            appointment: completed[index],
            latestVisit: history.value.visits?.at(-1) || null,
          })
        })
        setRecentPatients([...uniquePatients.values()])
      }
      if (departmentsResult.status === 'fulfilled') setDepartments(results(departmentsResult.value))
      if (correctionResult.status === 'fulfilled') setCorrections(results(correctionResult.value))
      setLoading(false)
    }
    load().catch((loadError) => { if (active) { setError(loadError.message || 'Could not load the doctor dashboard.'); setLoading(false) } })
    return () => { active = false }
  }, [])

  const todaysAppointments = appointments.filter((item) => item.appointment_date === today)
    .sort((a, b) => a.start_time.localeCompare(b.start_time) || Number(a.booking_number) - Number(b.booking_number))
  const bookedPatients = todaysAppointments.filter((item) => ['BOOKED', 'CONFIRMED'].includes(item.status))
  const checkedInPatients = todaysAppointments.filter((item) => ['CHECKED_IN', 'IN_CONSULTATION'].includes(item.status))
  const upcomingAppointments = appointments.filter((item) => item.appointment_date > today
    && !['CANCELLED', 'RESCHEDULED', 'AFFECTED_BY_LEAVE', 'NO_SHOW'].includes(item.status))
    .sort((a, b) => `${a.appointment_date} ${a.start_time}`.localeCompare(`${b.appointment_date} ${b.start_time}`) || Number(a.booking_number) - Number(b.booking_number))
  const correction = corrections[0]

  async function changeAppointment(item, nextStatus) {
    try {
      const updated = await appointmentService.updateStatus(item.id, { status: nextStatus })
      setAppointments((current) => current.map((row) => row.id === item.id ? { ...row, ...updated } : row))
      onToast(nextStatus === 'COMPLETED'
        ? (updated.prescription_status === 'PUBLISHED' ? 'Visit completed. Prescription published to the patient.' : 'Visit marked completed.')
        : 'Consultation started.')
      return updated
    } catch (actionError) { onToast(actionError.message); return null }
  }

  async function openPatientHistory(item) {
    setPatientHistory({ loading: true })
    try { setPatientHistory(await appointmentService.patientHistory(item.id)) }
    catch (actionError) { setPatientHistory({ error: actionError.message }) }
  }

  useEffect(() => {
    const refreshToday = async () => {
      try {
        const rows = results(await appointmentService.list({ appointment_date: today }))
        setAppointments((current) => [...current.filter((item) => item.appointment_date !== today), ...rows])
      } catch (refreshError) {
        setError(refreshError.message || 'Could not refresh today’s appointments.')
      }
    }
    const timer = window.setInterval(refreshToday, 15000)
    return () => window.clearInterval(timer)
  }, [today])

  async function confirmProfile() {
    setSaving(true)
    try { setProfile(await doctorService.confirmOnboarding()); onToast('Profile details confirmed.') }
    catch (actionError) { onToast(actionError.message) }
    finally { setSaving(false) }
  }

  async function requestCorrection(event) {
    event.preventDefault(); setSaving(true)
    try {
      await doctorService.requestDepartmentCorrection({ requested_department: department, reason })
      setCorrections(results(await doctorService.ownDepartmentCorrections()))
      setDepartment(''); setReason(''); onToast('Department correction sent for review.')
    } catch (actionError) { onToast(actionError.message) }
    finally { setSaving(false) }
  }

  return <div className="doctor-dashboard">
    <header className="doctor-welcome">
      <div><span className="eyebrow">DOCTOR WORKSPACE</span><h1>Welcome, {doctorName(profile?.full_name || user.full_name)}</h1><p>Your profile, consulting hours and patient visits for today.</p></div>
      <div className="doctor-verification">
        <span className={`doctor-verified-mark ${profile?.onboarding_confirmed ? 'is-verified' : ''}`}><CheckCircle2 size={17} />{profile?.onboarding_confirmed ? 'Profile verified' : 'Profile needs verification'}</span>
        <span className={`doctor-schedule-mark ${profile?.schedule_verified ? 'is-active' : ''}`}>{profile?.schedule_verified ? 'Schedule active' : 'Schedule incomplete'}</span>
      </div>
    </header>

    {error && <ErrorPanel message={error} />}
    {loading && <section className="doctor-surface doctor-loading">Loading your doctor dashboard…</section>}
    {!loading && profile && <>
      <section className="doctor-profile-grid" aria-label="Doctor profile details">
        <article className="doctor-info-card"><span className="doctor-info-icon"><HeartPulse size={18} /></span><div><small>Department</small><b>{profile.department || 'Not assigned'}</b></div></article>
        <article className="doctor-info-card"><span className="doctor-info-icon"><Stethoscope size={18} /></span><div><small>Specialization</small><b>{profile.specialization || 'Not provided'}</b></div></article>
        <article className="doctor-info-card"><span className="doctor-info-icon"><ClipboardList size={18} /></span><div><small>Qualification</small><b>{profile.qualification || 'Not provided'}</b></div></article>
        <article className="doctor-info-card"><span className="doctor-info-icon"><Mail size={18} /></span><div><small>Contact</small><b>{profile.email || user.email}</b><span>{profile.phone || user.phone || 'Phone not provided'}</span></div></article>
      </section>

      {!profile.onboarding_confirmed && <section className="doctor-confirm-card"><div><b>Verify your profile details</b><p>Review your professional information and administrator-assigned department before confirming.</p></div><button className="button button-primary" disabled={saving} onClick={confirmProfile}>{saving ? 'Saving…' : 'Confirm details'}</button></section>}

      <section className="doctor-surface">
        <div className="doctor-section-heading"><div><span className="eyebrow">WEEKLY CONSULTING HOURS</span><h2>Schedule</h2></div>{user.permissions?.includes('doctor.schedule.manage_own') && <button className="button button-outline" onClick={() => onNavigate('schedule')}><ClipboardList size={15} /> Edit schedule</button>}</div>
        <div className="doctor-week-grid">{DOCTOR_WEEKDAYS.map((day, index) => {
          const dayEntries = schedules.filter((item) => Number(item.day_of_week) === index && item.is_active)
          return <article className={`doctor-day-card ${dayEntries.length ? 'has-hours' : 'no-hours'}`} key={day}><b>{day}</b>{dayEntries.length ? dayEntries.map((entry) => <span key={entry.id}>{formatClock(entry.start_time)} – {formatClock(entry.end_time)}</span>) : <span className="doctor-day-unavailable">Unavailable</span>}</article>
        })}</div>
        {!schedules.length && <p className="doctor-inline-note">No weekly hours are set. Add consulting days to make appointment slots available.</p>}
      </section>

      <section className="doctor-surface">
        <div className="doctor-section-heading"><div><span className="eyebrow">ROUNDS SCHEDULE</span><h2>Weekly rounds</h2></div>{user.permissions?.includes('doctor.rounds.manage_own') && <button className="button button-outline" onClick={() => onNavigate('rounds')}><CalendarDays size={15} /> Manage rounds</button>}</div>
        {rounds.length ? <div className="doctor-week-grid">{rounds.map((item) => <article className="doctor-day-card has-hours" key={item.id}><b>{item.day}</b><span>{formatClock(item.start_time)} – {formatClock(item.end_time)}</span>{item.notes && <small>{item.notes}</small>}</article>)}</div> : <p className="doctor-inline-note">No rounds times configured. Rounds are managed separately from appointment availability.</p>}
      </section>

      <section className="doctor-surface">
        <div className="doctor-section-heading"><div><span className="eyebrow">TODAY · {formatDayDate(today)}</span><h2>Booked Patients</h2></div><span className="doctor-count-pill">{bookedPatients.length}</span></div>
        <DoctorAppointmentsTable rows={bookedPatients} empty={loading ? 'Loading booked patients…' : 'No patients are waiting for check-in.'} canUpdate={false} canView={canViewAppointments} onOpenAppointments={() => onNavigate('appointments')} />
      </section>

      <section className="doctor-surface">
        <div className="doctor-section-heading"><div><span className="eyebrow">TODAY · {formatDayDate(today)}</span><h2>Checked-in Patients</h2></div><span className="doctor-count-pill">{checkedInPatients.length}</span></div>
        <DoctorAppointmentsTable rows={checkedInPatients} empty={loading ? 'Loading checked-in patients…' : 'No patients have checked in yet.'} canUpdate={canUpdateAppointments} canPrescribe={canPrescribe} onPrescribe={setPrescriptionAppointment} canView={canViewAppointments} checkedIn onUpdate={changeAppointment} onPatientDetails={openPatientHistory} onOpenAppointments={() => onNavigate('appointments')} />
      </section>

      <div className="doctor-dashboard-columns">
        <section className="doctor-surface">
          <div className="doctor-section-heading"><div><span className="eyebrow">COMING UP</span><h2>Upcoming appointments</h2></div><span className="doctor-count-pill">{upcomingAppointments.length}</span></div>
          <DoctorAppointmentsTable rows={upcomingAppointments.slice(0, 6)} empty="No upcoming appointments." compact canView={canViewAppointments} onOpenAppointments={() => onNavigate('appointments')} />
        </section>
        <section className="doctor-surface">
          <div className="doctor-section-heading"><div><span className="eyebrow">CARE PLAN</span><h2>Upcoming follow-ups</h2></div></div>
          <div className="doctor-followup-list">{dashboard?.upcoming_follow_ups?.length ? dashboard.upcoming_follow_ups.map((visit) => <article key={`${visit.appointment_reference}-${visit.date}`}><span className="doctor-followup-date">{formatDayDate(visit.date)}</span><b>{visit.patient_name}</b><small>{visit.appointment_reference}</small></article>) : <div className="doctor-empty-state">No upcoming follow-ups.</div>}</div>
        </section>
      </div>

      <section className="doctor-surface">
        <div className="doctor-section-heading"><div><span className="eyebrow">RECENT VISITS</span><h2>Recently consulted patients</h2></div></div>
        {recentPatients.length ? <div className="doctor-recent-patients">{recentPatients.map(({ patient, appointment, latestVisit }) => <article key={appointment.id}><div className="doctor-patient-avatar">{initials(patient.full_name)}</div><div><b>{patient.full_name}</b><small>{formatDayDate(appointment.appointment_date)} · {appointment.reference_number}</small>{latestVisit?.diagnosis && <p>{latestVisit.diagnosis}</p>}</div><span className="doctor-visit-count">{patient.registration_number || `${patient.age ?? '—'} yrs`}</span></article>)}</div> : <div className="doctor-empty-state">No recent completed visits are available.</div>}
      </section>

      <section className="doctor-surface doctor-correction-surface">
        <div className="doctor-section-heading"><div><span className="eyebrow">PROFILE SUPPORT</span><h2>Department correction</h2></div>{correction && <Status value={correction.status} />}</div>
        {correction && <div className="doctor-correction-status"><b>{correction.current_department}</b><span>Requested</span><b>{correction.requested_department}</b><Status value={correction.status} /><small>{correction.reason}</small></div>}
        {!correction || ['REJECTED', 'APPROVED'].includes(correction.status) ? <form className="doctor-correction-form" onSubmit={requestCorrection}><Field label="Request department"><select required value={department} onChange={(event) => setDepartment(event.target.value)}><option value="">Choose a department</option>{departments.filter((item) => String(item.id) !== String(profile.department_id)).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></Field><Field label="Reason for correction"><input required maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} placeholder="Explain the requested correction" /></Field><button className="button button-primary" disabled={saving || !department || !reason.trim()}>{saving ? 'Sending…' : 'Submit request'}</button></form> : <p className="doctor-inline-note">Your department correction request is awaiting administrator review.</p>}
      </section>
    </>}
    {patientHistory && <PatientHistoryModal data={patientHistory} onClose={() => setPatientHistory(null)} />}
    {prescriptionAppointment && <ConsultationPrescriptionModal appointment={prescriptionAppointment} onClose={() => setPrescriptionAppointment(null)} onSaved={() => { const appointmentId = prescriptionAppointment.id; setAppointments((current) => current.map((row) => row.id === appointmentId ? { ...row, prescription_status: 'DRAFT' } : row)); setPrescriptionAppointment(null); onToast('Prescription draft saved.') }} />}
  </div>
}

function DoctorAppointmentsTable({ rows, empty, canUpdate, canPrescribe, onPrescribe, canView, onUpdate, onOpenAppointments, checkedIn = false, onPatientDetails, compact = false }) {
  async function openPrescription(item) {
    let appointment = item
    if (item.status === 'CHECKED_IN') {
      const started = await onUpdate(item, 'IN_CONSULTATION')
      if (!started) return
      appointment = { ...item, ...started }
    }
    onPrescribe(appointment)
  }
  return rows.length ? <div className="doctor-table-wrap"><table className="doctor-data-table"><thead><tr><th>Patient</th><th>Registration #</th><th>Date</th><th>Time</th><th>Booking #</th><th>Reference</th>{checkedIn && <th>Checked in</th>}{!compact && <th>Queue</th>}<th>Status</th><th>Actions</th></tr></thead><tbody>{rows.map((item) => <tr key={item.id}><td><b>{item.patient_name || 'Patient'}</b></td><td>{item.patient_registration_number || 'Not recorded'}</td><td>{formatDayDate(item.appointment_date)}</td><td>{formatClock(item.start_time)} – {formatClock(item.end_time)}</td><td><b>{item.booking_number}</b></td><td><span className="ref-code">{item.reference_number}</span></td>{checkedIn && <td>{formatCheckInTime(item.checked_in_at)}</td>}{!compact && <td>{item.queue_number ? `#${item.queue_number}` : '—'}</td>}<td><Status value={item.status} /></td><td><div className="heading-actions">{canUpdate && item.status === 'CHECKED_IN' && <button className="text-button" onClick={() => onUpdate(item, 'IN_CONSULTATION')}>Start consultation</button>}{canPrescribe && (item.status === 'IN_CONSULTATION' || (item.status === 'CHECKED_IN' && canUpdate)) && <button className="text-button" onClick={() => openPrescription(item)}>{item.status === 'CHECKED_IN' ? 'Start consultation & prescribe' : item.prescription_status === 'DRAFT' ? 'Edit draft' : 'Add prescription'}</button>}{canUpdate && item.status === 'IN_CONSULTATION' && <button className="text-button" onClick={() => onUpdate(item, 'COMPLETED')}>Complete visit</button>}{checkedIn && canView && !item.is_guest && <button className="text-button" onClick={() => onPatientDetails(item)}>Patient details</button>}{(!checkedIn || item.is_guest) && canView && <button className="text-button" onClick={onOpenAppointments}>Open appointment</button>}</div></td></tr>)}</tbody></table></div> : <div className="doctor-empty-state">{empty}</div>
}

function Overview({ user, onToast }) {
  const [summary, setSummary] = useState(null)
  const [doctorSummary, setDoctorSummary] = useState(null)
  const [onboarding, setOnboarding] = useState(null)
  const [departmentCorrections, setDepartmentCorrections] = useState([])
  const [appointments, setAppointments] = useState([])
  const [departments, setDepartments] = useState([])
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    const requests = user.primary_role === 'ADMIN'
      ? [reportService.dashboard(), appointmentService.list(), departmentService.publicList()]
      : [appointmentService.list(), departmentService.publicList()]
    if (user.primary_role === 'DOCTOR') {
      doctorService.dashboard().then((data) => { if (active) setDoctorSummary(data) }).catch((error) => { if (active) setError(error.message) })
      doctorService.onboarding().then((data) => { if (active) setOnboarding(data) }).catch((error) => { if (active) setError(error.message) })
    }
    if (user.primary_role === 'ADMIN') doctorService.departmentCorrectionRequests().then((data) => { if (active) setDepartmentCorrections(results(data)) }).catch((error) => { if (active) setError(error.message) })
    Promise.allSettled(requests).then((values) => {
      if (!active) return
      const offset = user.primary_role === 'ADMIN' ? 1 : 0
      if (user.primary_role === 'ADMIN' && values[0].status === 'fulfilled') setSummary(values[0].value)
      const appt = values[offset]
      if (appt.status === 'fulfilled') setAppointments(results(appt.value))
      else setError(appt.reason.message)
      const dept = values[offset + 1]
      if (dept.status === 'fulfilled') setDepartments(results(dept.value))
    })
    return () => { active = false }
  }, [user.primary_role])
  const activeQueueStatuses = ['BOOKED', 'CONFIRMED', 'CHECKED_IN', 'IN_CONSULTATION']
  const isReceptionist = user.primary_role === 'STAFF' && user.staff_subtype === 'RECEPTIONIST'
  const visibleAppointments = appointments.filter((item) => isReceptionist
    ? !item.patient_is_deleted
    : (!item.patient_is_deleted || !activeQueueStatuses.includes(item.status)))
  const today = visibleAppointments.filter((a) => a.appointment_date === dateToday())
  const upcoming = visibleAppointments.filter((a) => a.appointment_date >= dateToday() && !['CANCELLED', 'RESCHEDULED'].includes(a.status))
  return <><PageHeading eyebrow="YOUR HOSPITAL AT A GLANCE" title={`Good day, ${firstName(user.full_name)}.`} subtitle="Here’s what’s happening across your care today." actions={<span className="date-chip"><CalendarDays size={15} />{new Date().toLocaleDateString('en', { weekday: 'long', month: 'short', day: 'numeric' })}</span>} />
    <div className="welcome-strip"><div className="welcome-icon"><HeartPulse size={20} /></div><div><b>{welcomeLine(user.primary_role)}</b><span>{roleWelcome(user)}</span></div><span className="strip-decoration">✳</span></div>
    {error && <ErrorPanel message={error} />}
    {user.primary_role === 'ADMIN' && departmentCorrections.length > 0 && <DepartmentCorrectionReview rows={departmentCorrections} onReviewed={(id) => setDepartmentCorrections((rows) => rows.filter((row) => row.id !== id))} onToast={onToast} />}
    {user.primary_role === 'DOCTOR' && onboarding && <DoctorOnboardingPanel data={onboarding} departments={departments} summary={doctorSummary} onUpdate={setOnboarding} onToast={onToast} />}
    <div className="stat-grid">{user.primary_role === 'ADMIN' && summary ? <><Stat label="Active departments" value={summary.totals?.departments} icon={HeartPulse} accent="blue" foot="Across the hospital" /><Stat label="Doctors" value={summary.totals?.doctors} icon={Stethoscope} accent="mint" foot="Active care providers" /><Stat label="Registered patients" value={summary.totals?.patients} icon={Users} accent="purple" foot="Patient accounts" /><Stat label="Appointments today" value={summary.today_appointments?.total} icon={CalendarDays} accent="peach" foot={`${summary.today_appointments?.confirmed || 0} confirmed`} /></> : <><Stat label={user.primary_role === 'PATIENT' ? 'Upcoming visits' : user.primary_role === 'DOCTOR' ? 'Appointments today' : 'Assigned work'} value={user.primary_role === 'DOCTOR' ? today.length : upcoming.length} icon={CalendarDays} accent="blue" foot={user.primary_role === 'DOCTOR' ? 'Scheduled for today' : 'In your care calendar'} /><Stat label="Departments" value={departments.length} icon={HeartPulse} accent="mint" foot="Hospital services" /><Stat label="Appointments" value={visibleAppointments.length} icon={ClipboardList} accent="purple" foot="Visible to your account" /><Stat label="Notifications" value="—" icon={Activity} accent="peach" foot="Updates for your account" /></>}</div>
    {user.primary_role === 'PATIENT' && <PatientOPPanel onToast={onToast} />}
    {user.primary_role === 'DOCTOR' && doctorSummary && <section className="panel"><div className="panel-head"><div><span className="eyebrow">TODAY'S WORKFLOW</span><h3>Consultation queue and follow-ups</h3></div><span className="count-pill">{doctorSummary.date}</span></div><div className="stat-grid">{[['Checked in', doctorSummary.checked_in], ['Waiting', doctorSummary.waiting], ['In consultation', doctorSummary.in_consultation], ['Completed visits', doctorSummary.completed], ['No-show', doctorSummary.no_show], ['Pending leave', doctorSummary.pending_leave_requests]].map(([label, value]) => <div className="profile-detail" key={label}><small>{label}</small><b>{value}</b></div>)}</div><h4>Upcoming follow-ups</h4>{doctorSummary.upcoming_follow_ups?.length ? doctorSummary.upcoming_follow_ups.map((visit) => <p key={`${visit.appointment_reference}-${visit.date}`}>{visit.date} · {visit.patient_name} · {visit.appointment_reference}</p>) : <small>No upcoming follow-ups.</small>}</section>}
    <div className="content-grid"><section className="panel"><div className="panel-head"><div><span className="eyebrow">{user.primary_role === 'ADMIN' ? 'HOSPITAL OVERVIEW' : 'YOUR CARE'}</span><h3>{user.primary_role === 'PATIENT' ? 'Upcoming appointments' : 'Appointment activity'}</h3></div><span className="count-pill">{upcoming.length} upcoming</span></div><AppointmentsTable rows={(user.primary_role === 'DOCTOR' ? visibleAppointments : upcoming).slice(0, 5)} empty="No upcoming appointments found." showReceptionDetails={isReceptionist} /></section><section className="panel"><div className="panel-head"><div><span className="eyebrow">DIRECTORY</span><h3>Departments</h3></div><span className="count-pill">{departments.length} listed</span></div><div className="department-list">{departments.slice(0, 5).map((d) => <div className="department-row" key={d.id}><span className="dept-symbol"><HeartPulse size={16} /></span><span><b>{d.name}</b><small>{d.floor_location || 'Hospital department'}</small></span><span className="status-dot" /></div>)}{!departments.length && <Empty text="Department directory is unavailable." />}</div><div className="panel-foot">Public hospital directory</div></section></div>
    {user.primary_role === 'PATIENT' && user.permissions?.includes('chatbot.patient_assistant.use') && <section className="patient-assistant-section"><div><span className="eyebrow">PRIVATE PATIENT ASSISTANT</span><h2>Appointments, with your care team</h2><p>Ask about your visits or book with a doctor using live availability.</p></div><Chatbot user={user} inline /></section>}
    <div className="dashboard-note"><ShieldCheck size={16} /><span>Information shown here reflects the access assigned to your account.</span><span className="note-id">{user.registration_number || roleLabel(user.primary_role, user.staff_subtype)}</span></div>
  </>
}

function DepartmentCorrectionReview({ rows, onReviewed, onToast }) {
  return <section className="panel"><div className="panel-head"><div><span className="eyebrow">ADMIN REVIEW</span><h3>Department correction requests</h3></div><span className="count-pill">{rows.length} pending</span></div><div className="notification-list">{rows.map((row) => <article className="notification-row" key={row.id}><div><b>{row.doctor}: {row.current_department} → {row.requested_department}</b><p>{row.reason}</p></div><button className="button button-primary" onClick={async () => { try { await doctorService.reviewDepartmentCorrection(row.id, true); onReviewed(row.id); onToast('Department correction approved.') } catch (error) { onToast(error.message) } }}>Approve</button><button className="button button-quiet" onClick={async () => { try { await doctorService.reviewDepartmentCorrection(row.id, false); onReviewed(row.id); onToast('Department correction rejected.') } catch (error) { onToast(error.message) } }}>Reject</button></article>)}</div></section>
}

function DoctorOnboardingPanel({ data, departments, summary, onUpdate, onToast }) {
  const [department, setDepartment] = useState('')
  const [reason, setReason] = useState('')
  return <section className="panel"><div className="panel-head"><div><span className="eyebrow">DOCTOR PROFILE</span><h3>Welcome, Dr. {data.full_name}</h3></div><Status value={data.schedule_verified ? 'Verified' : 'Schedule needed'} /></div><div className="profile-detail-grid"><span><small>Assigned department</small><b>{data.department}</b></span><span><small>Specialization</small><b>{data.specialization}</b></span><span><small>Qualification</small><b>{data.qualification || 'Not provided'}</b></span></div><p>{data.weekly_schedule?.length ? data.weekly_schedule.map((s) => `${s.day} ${s.start_time}–${s.end_time}`).join(' · ') : 'Add weekly consulting days and hours to enable appointment booking.'}</p>{!data.onboarding_confirmed && <button className="button button-primary" onClick={async () => { try { onUpdate(await doctorService.confirmOnboarding()); onToast('Profile details confirmed.') } catch (error) { onToast(error.message) } }}>I verified my profile details</button>}<h4>Upcoming appointments</h4>{summary?.upcoming_appointments?.length ? summary.upcoming_appointments.map((visit) => <p key={visit.reference_number}>{visit.appointment_date} · {visit.start_time} · {visit.reference_number}</p>) : <small>No upcoming appointments.</small>}<h4>Upcoming follow-ups</h4>{summary?.upcoming_follow_ups?.length ? summary.upcoming_follow_ups.map((visit) => <p key={`${visit.appointment_reference}-${visit.date}`}>{visit.date} · {visit.patient_name} · {visit.appointment_reference}</p>) : <small>No upcoming follow-ups.</small>}<div className="form-row" style={{ marginTop: 16 }}><label className="filter-label">Request department correction<select value={department} onChange={(event) => setDepartment(event.target.value)}><option value="">Select department</option>{departments.filter((item) => String(item.id) !== String(data.department_id)).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label><label className="filter-label">Reason<input value={reason} onChange={(event) => setReason(event.target.value)} maxLength={500} /></label><button className="button button-quiet" disabled={!department || !reason.trim()} onClick={async () => { try { await doctorService.requestDepartmentCorrection({ requested_department: department, reason }); setDepartment(''); setReason(''); onToast('Department correction sent for administrator review.') } catch (error) { onToast(error.message) } }}>Request review</button></div></section>
}

function PatientOPPanel({ onToast }) {
  const [op, setOp] = useState(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const load = useCallback(() => opPaymentService.current().then(setOp).catch((e) => setError(e.message)), [])
  useEffect(() => { load() }, [load])
  async function beginPayment() {
    setBusy(true); setError(''); setMessage('')
    try {
      const result = await opPaymentService.createOnlineOrder()
      if (!result.gateway_configured) {
        setMessage(result.message)
        await load()
        return
      }
      const script = document.createElement('script')
      script.src = 'https://checkout.razorpay.com/v1/checkout.js'
      script.onload = () => {
        const checkout = new window.Razorpay({
          key: result.key_id,
          order_id: result.order_id,
          amount: Math.round(Number(result.payment.amount) * 100),
          currency: 'INR',
          name: 'MediCare Hospital',
          description: `${result.payment.payment_type} OP fee`,
          handler: async (response) => {
            try {
              await opPaymentService.verifyOnlinePayment({
                order_id: response.razorpay_order_id,
                payment_id: response.razorpay_payment_id,
                signature: response.razorpay_signature,
              })
              setMessage('Online payment verified. OP validity is active.')
              await load()
            } catch (e) { setError(e.message) }
          },
        })
        checkout.open()
      }
      script.onerror = () => setError('Unable to load the online payment provider. Your payment is still pending.')
      document.body.appendChild(script)
    } catch (e) { setError(e.message) } finally { setBusy(false) }
  }
  async function downloadReceipt(paymentId) {
    try { savePdf(await opPaymentService.receipt(paymentId), `op-receipt-${paymentId}.pdf`) }
    catch (e) { onToast(e.message) }
  }
  if (!op) return <section className="panel op-panel"><div className="panel-head"><div><span className="eyebrow">OUTPATIENT REGISTRATION</span><h3>OP validity and payments</h3></div></div><div className="op-panel-body">Loading OP details…</div></section>
  const current = op.current_payment
  return <section className="panel op-panel">
    <div className="panel-head"><div><span className="eyebrow">OUTPATIENT REGISTRATION</span><h3>OP validity and payments</h3></div><Status value={op.status_label || op.status} /></div>
    <div className="op-panel-body">
      <div className="op-summary-grid"><div><small>Valid from</small><b>{op.valid_from || 'Not paid'}</b></div><div><small>Valid through</small><b>{op.valid_through || 'Not active'}</b></div><div><small>Next renewal date</small><b>{op.next_renewal_date || '—'}</b></div><div><small>Payment status</small><b>{current?.status || op.payment_status || 'Pending'}</b></div><div><small>Payment method</small><b>{current?.method || 'Not paid'}</b></div></div>
      {op.initial_payment_required && <p className="op-renewal-note">Your initial OP payment is pending. Pay ₹{Number(op.amount_due || 150).toFixed(2)} online or at hospital reception.</p>}
      {op.renewal_required && <p className="op-renewal-note">OP renewal is due. Pay ₹{Number(op.amount_due || 150).toFixed(2)} online or at hospital reception before check-in.</p>}
      {current?.transaction_reference && <p className="muted">Current reference: {current.transaction_reference}</p>}
      <div className="op-payment-actions"><button type="button" className="button button-outline" onClick={beginPayment} disabled={busy || op.status === 'ACTIVE' || op.status === 'EXPIRING'}>{busy ? 'Preparing payment…' : 'Pay online'}</button><span className="muted">Cash payments are recorded by reception.</span></div>
      {error && <div className="inline-error profile-message" role="alert">{error}</div>}{message && <div className="inline-success profile-message" role="status">{message}</div>}
      <h4>Payment history</h4>
      <DataTable headers={['Type', 'Amount', 'Status', 'Method', 'Paid at', 'Receipt']} rows={(op.payments || []).map((payment) => [payment.payment_type, `₹${Number(payment.amount).toFixed(2)}`, <Status value={payment.status} />, payment.method || '—', payment.paid_at ? new Date(payment.paid_at).toLocaleString() : '—', payment.status === 'PAID' ? <button type="button" className="text-button" onClick={() => downloadReceipt(payment.id)}>Download receipt</button> : '—'])} empty="No OP payment transactions yet." />
    </div>
  </section>
}

function Appointments({ user, onToast }) {
  const [rows, setRows] = useState([]); const [departments, setDepartments] = useState([]); const [doctors, setDoctors] = useState([])
  const [loading, setLoading] = useState(true)
  const [filters, setFilters] = useState({ status: '', appointment_date: '' }); const [search, setSearch] = useState(''); const [booking, setBooking] = useState(false); const [rescheduling, setRescheduling] = useState(null)
  const [checkingIn, setCheckingIn] = useState(null)
  const [patientHistory, setPatientHistory] = useState(null)
  const [prescriptionAppointment, setPrescriptionAppointment] = useState(null)
  const patient = user.primary_role === 'PATIENT'
  const doctor = user.primary_role === 'DOCTOR' && user.permissions?.includes('appointment.update_status_assigned')
  const canCheckIn = user.primary_role === 'STAFF' && user.staff_subtype === 'RECEPTIONIST'
    && user.permissions?.includes('appointment.manage_all')
  const refresh = useCallback(() => {
    setLoading(true)
    const query = search.trim()
    const isAppointmentId = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(query)
    const requestFilters = { ...filters }
    if (query) requestFilters[isAppointmentId ? 'appointment_id' : 'search'] = query
    return appointmentService.list(requestFilters).then((data) => setRows(results(data))).catch((error) => { setRows([]); onToast(error.message) }).finally(() => setLoading(false))
  }, [filters, search, onToast])
  useEffect(() => { refresh() }, [refresh])
  useEffect(() => { departmentService.publicList().then((d) => setDepartments(results(d))).catch((e) => onToast(e.message)); doctorService.list({}, true).then((d) => setDoctors(results(d))).catch((e) => onToast(e.message)) }, [])
  const canPrescribe = doctor && user.permissions?.includes('prescription.create_assigned')
  async function updateAppointment(row, status) {
    try { await appointmentService.updateStatus(row.id, { status }); onToast(status === 'IN_CONSULTATION' ? 'Consultation started.' : status === 'COMPLETED' ? 'Visit completed.' : 'Appointment marked as no-show.'); refresh() }
    catch (error) { onToast(error.message) }
  }
  async function openPatientHistory(row) {
    setPatientHistory({ loading: true })
    try { setPatientHistory(await appointmentService.patientHistory(row.id)) }
    catch (error) { setPatientHistory({ error: error.message }) }
  }
  async function downloadVisitSummary(row) {
    try { savePdf(await appointmentService.visitSummary(row.id), `visit-summary-${row.reference_number}.pdf`) }
    catch (error) { onToast(error.message) }
  }
  return <><PageHeading eyebrow="CARE CALENDAR" title={patient ? 'My appointments' : 'Appointments'} subtitle={patient ? 'Keep track of your upcoming and previous visits.' : 'Appointments visible within your assigned access.'} actions={patient && <button className="button button-primary" onClick={() => setBooking(true)}>+ Book appointment</button>} />
    <div className="filter-row">{canCheckIn && <label className="filter-label">Search appointments<input type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Name, registration number, or appointment ID" /></label>}<label className="filter-label">Status<select value={filters.status} onChange={(e) => setFilters({ ...filters, status: e.target.value })}><option value="">All statuses</option>{['BOOKED','CONFIRMED','CHECKED_IN','IN_CONSULTATION','COMPLETED','NO_SHOW','CANCELLED','RESCHEDULED','AFFECTED_BY_LEAVE'].map((s) => <option key={s}>{s}</option>)}</select></label><label className="filter-label">Date<input type="date" value={filters.appointment_date} onChange={(e) => setFilters({ ...filters, appointment_date: e.target.value })} /></label><button className="button button-quiet" onClick={() => { setFilters({ status: '', appointment_date: '' }); setSearch('') }}>Clear filters</button></div>
    <section className="panel"><AppointmentsTable rows={rows.filter((item) => canCheckIn
      ? !item.patient_is_deleted
      : (!item.patient_is_deleted || !['BOOKED', 'CONFIRMED', 'CHECKED_IN', 'IN_CONSULTATION'].includes(item.status)))} empty={loading ? 'Loading appointments…' : 'No appointments match these filters.'} onCancel={async (row) => { try { await appointmentService.cancel(row.id, { reason: 'Cancelled by patient' }); onToast('Appointment cancelled.'); refresh() } catch (e) { onToast(e.message) } }} onReschedule={setRescheduling} patient={patient} canCheckIn={canCheckIn} doctor={doctor} canPrescribe={canPrescribe} onPrescribe={setPrescriptionAppointment} onCheckIn={setCheckingIn} onUpdateStatus={updateAppointment} onPatientHistory={openPatientHistory} onVisitSummary={downloadVisitSummary} /></section>
    {booking && <BookingModal departments={departments} doctors={doctors} onClose={() => setBooking(false)} onBooked={(bookingNumber) => { setBooking(false); onToast(`Appointment booked. Booking number ${bookingNumber}.`); refresh() }} />}
    {rescheduling && <RescheduleModal appointment={rescheduling} doctors={doctors} onClose={() => setRescheduling(null)} onRescheduled={(bookingNumber) => { setRescheduling(null); onToast(`Appointment rescheduled. New booking number ${bookingNumber}.`); refresh() }} />}
    {checkingIn && <CheckInModal appointment={checkingIn} onClose={() => setCheckingIn(null)} onUpdatePayment={async (payload) => { const payment = await opPaymentService.updateReceptionPayment(checkingIn.id, payload); onToast(payment.status === 'PAID' ? 'Payment confirmed and receipt created.' : 'Payment marked unpaid.'); refresh(); return payment }} onSubmit={async (payload) => { try { await appointmentService.checkIn(checkingIn.id, payload); setCheckingIn(null); onToast('Patient checked in. Queue number assigned.'); refresh() } catch (error) { onToast(error.message) } }} />}
    {patientHistory && <PatientHistoryModal data={patientHistory} onClose={() => setPatientHistory(null)} />}
    {prescriptionAppointment && <ConsultationPrescriptionModal appointment={prescriptionAppointment} onClose={() => setPrescriptionAppointment(null)} onSaved={() => { setPrescriptionAppointment(null); onToast('Prescription saved.'); refresh() }} />}
  </>
}

function ConsultationPrescriptionModal({ appointment, onClose, onSaved }) {
  const [existing, setExisting] = useState(null)
  const [patientDetails, setPatientDetails] = useState(null)
  const [medicineCatalog, setMedicineCatalog] = useState([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [form, setForm] = useState({ diagnosis_summary: '', reason_for_visit: '', clinical_observations: '', clinical_notes: '', doctor_advice: '', follow_up_date: '', follow_up_instructions: '', items: [], lab_tests: [] })
  useEffect(() => { Promise.all([prescriptionService.list({ appointment: appointment.id }), appointmentService.patientHistory(appointment.id), prescriptionService.medicineCatalog()]).then(([data, history, medicines]) => { setPatientDetails(history.patient); setMedicineCatalog(results(medicines)); const found = results(data)[0]; if (found) { setExisting(found); setForm({ diagnosis_summary: found.diagnosis_summary || '', reason_for_visit: found.reason_for_visit || '', clinical_observations: found.clinical_observations || '', clinical_notes: found.clinical_notes || '', doctor_advice: found.doctor_advice || '', follow_up_date: found.follow_up_date || '', follow_up_instructions: found.follow_up_instructions || '', items: found.items || [], lab_tests: found.lab_tests || [] }) } }).catch((e) => setError(e.message)).finally(() => setLoading(false)) }, [appointment.id])
  function updateList(key, index, field, value) { setForm((prev) => ({ ...prev, [key]: prev[key].map((row, i) => i === index ? { ...row, [field]: value } : row) })) }
  async function submit(event) { event.preventDefault(); setBusy(true); setError(''); const payload = { ...form, appointment: appointment.id, items: form.items.filter((row) => row.medicine_name?.trim()).map((row) => { const match = medicineCatalog.find((medicine) => medicine.name.trim().toLowerCase() === row.medicine_name.trim().toLowerCase()); return { ...row, medicine: row.medicine || match?.id || null } }), lab_tests: form.lab_tests.filter((row) => row.name?.trim()) }; try { if (existing) await prescriptionService.update(existing.id, payload); else await prescriptionService.create(payload); onSaved() } catch (e) { setError(e.message) } finally { setBusy(false) } }
  return <div className="modal-backdrop"><section className="modal-card"><div className="modal-head"><div><span className="eyebrow">CONSULTATION RECORD</span><h3>Prescription for {appointment.patient_name}</h3><small>{appointment.reference_number}</small></div><button className="icon-button" onClick={onClose} aria-label="Close">×</button></div>{loading ? <p>Loading prescription…</p> : <form onSubmit={submit} className="form-stack">{appointment.status === 'IN_CONSULTATION' && <p className="muted">Saving creates a doctor-only draft. The patient can view it after the consultation is completed.</p>}<Field label="Diagnosis"><input required value={form.diagnosis_summary} onChange={(e) => setForm({ ...form, diagnosis_summary: e.target.value })} maxLength={255} /></Field><Field label="Reason for visit / symptoms"><textarea value={form.reason_for_visit} onChange={(e) => setForm({ ...form, reason_for_visit: e.target.value })} /></Field><Field label="Clinical observations"><textarea value={form.clinical_observations} onChange={(e) => setForm({ ...form, clinical_observations: e.target.value })} /></Field><Field label="Doctor notes"><textarea value={form.clinical_notes} onChange={(e) => setForm({ ...form, clinical_notes: e.target.value })} /></Field><h4>Medicines</h4>{form.items.map((item, i) => <div className="profile-detail-grid" key={i}>{[['medicine_name','Medicine'],['dosage','Dose'],['frequency','Frequency'],['duration_days','Days'],['quantity','Quantity'],['route','Route'],['food_instruction','Food instruction'],['instructions','Instructions']].map(([field,label]) => <Field key={field} label={label}><input value={item[field] ?? ''} onChange={(e) => updateList('items', i, field, field === 'duration_days' || field === 'quantity' ? Number(e.target.value) : e.target.value)} /></Field>)}<button type="button" className="text-button danger-text" onClick={() => setForm({ ...form, items: form.items.filter((_, index) => index !== i) })}>Remove medicine</button></div>)}<button type="button" className="button button-quiet" onClick={() => setForm({ ...form, items: [...form.items, { medicine_name: '', dosage: '', frequency: '', duration_days: 1, quantity: 1, route: '', food_instruction: '', instructions: '' }] })}>+ Add medicine</button><h4>Laboratory investigations</h4>{form.lab_tests.map((test, i) => <div className="profile-detail-grid" key={i}>{[['name','Test name'],['reason','Reason'],['instructions','Instructions'],['recommended_date','Recommended date']].map(([field,label]) => <Field key={field} label={label}><input type={field === 'recommended_date' ? 'date' : 'text'} value={test[field] ?? ''} onChange={(e) => updateList('lab_tests', i, field, e.target.value)} /></Field>)}<button type="button" className="text-button danger-text" onClick={() => setForm({ ...form, lab_tests: form.lab_tests.filter((_, index) => index !== i) })}>Remove test</button></div>)}{!form.lab_tests.length && <small>No laboratory tests prescribed.</small>}<button type="button" className="button button-quiet" onClick={() => setForm({ ...form, lab_tests: [...form.lab_tests, { name: '', reason: '', instructions: '', recommended_date: '' }] })}>+ Add laboratory test</button><Field label="Doctor advice"><textarea value={form.doctor_advice} onChange={(e) => setForm({ ...form, doctor_advice: e.target.value })} /></Field><Field label="Follow-up date"><input type="date" value={form.follow_up_date} onChange={(e) => setForm({ ...form, follow_up_date: e.target.value })} /></Field><Field label="Follow-up instructions"><textarea value={form.follow_up_instructions} onChange={(e) => setForm({ ...form, follow_up_instructions: e.target.value })} /></Field>{error && <div className="inline-error">{error}</div>}<div className="modal-actions"><button type="button" className="button button-quiet" onClick={onClose}>Cancel</button><button className="button button-primary" disabled={busy}>{busy ? 'Saving…' : appointment.status === 'IN_CONSULTATION' ? 'Save draft' : existing ? 'Save changes' : 'Save prescription'}</button></div></form>}</section></div>
}

function CheckInModal({ appointment, onClose, onSubmit, onUpdatePayment }) {
  const [registrationNumber, setRegistrationNumber] = useState('')
  const [contactValue, setContactValue] = useState('')
  const [busy, setBusy] = useState(false)
  const [paymentBusy, setPaymentBusy] = useState(false)
  const [paymentError, setPaymentError] = useState('')
  const [paymentMethod, setPaymentMethod] = useState('CASH')
  const [paymentReference, setPaymentReference] = useState('')
  const [op, setOp] = useState(appointment.op_registration)
  const opValid = appointment.is_guest || ['ACTIVE', 'EXPIRING'].includes(op?.status)
  async function submit(event) {
    event.preventDefault(); setBusy(true)
    await onSubmit({ registration_number: registrationNumber, contact_value: contactValue })
    setBusy(false)
  }
  async function updatePayment(status) {
    setPaymentBusy(true); setPaymentError('')
    try {
      const payment = await onUpdatePayment({ status, method: paymentMethod, payment_reference: paymentReference })
      setOp((current) => ({ ...current, status: payment.status === 'PAID' ? 'ACTIVE' : 'FIRST_TIME', status_label: payment.status === 'PAID' ? 'Active' : 'First-time / Payment Pending', is_valid: payment.status === 'PAID', valid_from: payment.valid_from, valid_through: payment.valid_through, amount_due: payment.status === 'PAID' ? '0.00' : payment.amount, renewal_required: false, initial_payment_required: payment.status !== 'PAID', payment_status: payment.status, payment_method: payment.method, current_payment: payment }))
    } catch (e) { setPaymentError(e.message) } finally { setPaymentBusy(false) }
  }
  return <div className="modal-backdrop"><section className="modal-card"><div className="modal-head"><div><span className="eyebrow">RECEPTION CHECK-IN</span><h3>Check in {appointment.patient_name}</h3><small>Booking #{appointment.booking_number} · {appointment.reference_number}</small></div><button className="icon-button" onClick={onClose} aria-label="Close"><X size={19} /></button></div>{!appointment.is_guest && <div className="checkin-op-card"><div><small>Patient type</small><b>{op?.patient_type_label || 'First-time Patient'}</b></div><div><small>OP status</small><Status value={op?.status_label || op?.status || 'Payment Pending'} /></div><div><small>Valid from</small><b>{op?.valid_from || 'Not paid'}</b></div><div><small>OP expiry date</small><b>{op?.valid_through || 'Not active'}</b></div><div><small>OP fee</small><b>₹{Number(op?.current_payment?.amount ?? op?.amount_due ?? 150).toFixed(2)}</b></div><div><small>Payment status</small><b>{op?.current_payment?.status || op?.payment_status || 'Pending'}</b></div><div><small>Payment method</small><b>{op?.current_payment?.method || op?.payment_method || 'Not paid'}</b></div><div><small>Renewal requirement</small><b>{op?.renewal_required ? 'Renewal due' : op?.initial_payment_required ? 'Initial payment due' : 'Not due'}</b></div>{op?.current_payment?.status !== 'PAID' && <><Field label="Payment method"><select value={paymentMethod} onChange={(event) => setPaymentMethod(event.target.value)}><option value="CASH">Cash</option></select></Field><Field label="Transaction / reference (optional)"><input maxLength="80" value={paymentReference} onChange={(event) => setPaymentReference(event.target.value)} /></Field><button type="button" className="button button-primary" onClick={() => updatePayment('PAID')} disabled={paymentBusy}>{paymentBusy ? 'Saving…' : 'Mark as Paid'}</button></>}{op?.current_payment?.status === 'PAID' && <><button type="button" className="button button-outline" onClick={() => updatePayment('PENDING')} disabled={paymentBusy}>{paymentBusy ? 'Saving…' : 'Mark as Unpaid'}</button><button type="button" className="text-button" onClick={async () => { try { savePdf(await opPaymentService.receipt(op.current_payment.id), `op-receipt-${op.current_payment.id}.pdf`) } catch (e) { setPaymentError(e.message) } }}>Open receipt</button></>}{paymentError && <div className="inline-error" role="alert">{paymentError}</div>}</div>}<form onSubmit={submit} className="form-stack">{!appointment.is_guest && <Field label="Patient registration number"><input required value={registrationNumber} onChange={(event) => setRegistrationNumber(event.target.value)} autoComplete="off" /></Field>}<Field label={appointment.is_guest ? 'Booked email address' : 'Registered email address'}><input required type="email" value={contactValue} onChange={(event) => setContactValue(event.target.value)} autoComplete="off" /></Field><div className="modal-actions"><button type="button" className="button button-quiet" onClick={onClose}>Cancel</button><button className="button button-primary" disabled={busy || !opValid}>{busy ? 'Checking…' : opValid ? 'Verify and check in' : 'Payment required before check-in'}</button></div></form></section></div>
}

function LegacyBookingModal({ departments, doctors, onClose, onBooked }) {
  const [form, setForm] = useState({ department: '', doctor: '', appointment_date: '', start_time: '', reason: '' })
  const [slots, setSlots] = useState([]); const [busy, setBusy] = useState(false); const [error, setError] = useState('')
  const filteredDoctors = doctors.filter((d) => !form.department || d.department === form.department)
  useEffect(() => { if (!form.doctor || !form.appointment_date) { setSlots([]); setError(''); return } doctorService.slots(form.doctor, form.appointment_date).then((d) => { setSlots(d.slots || []); setError(d.slots?.length ? '' : `${d.availability_explanation || 'No appointment slots are available.'}${d.next_available_slot ? ` Next available: ${d.next_available_slot.date} at ${d.next_available_slot.start_time}.` : ''}`) }).catch((e) => setError(e.message)) }, [form.doctor, form.appointment_date])
  async function submit(e) { e.preventDefault(); setBusy(true); setError(''); try { const appointment = await appointmentService.book({ doctor: form.doctor, appointment_date: form.appointment_date, start_time: form.start_time, reason: form.reason }); onBooked(appointment.booking_number) } catch (e) { setError(e.message) } finally { setBusy(false) } }
  return <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}><section className="modal-card"><div className="modal-head"><div><span className="eyebrow">NEW VISIT</span><h3>Book an appointment</h3></div><button className="icon-button" onClick={onClose} aria-label="Close"><X size={19} /></button></div><form onSubmit={submit} className="form-stack"><Field label="Department"><select required value={form.department} onChange={(e) => setForm({ ...form, department: e.target.value, doctor: '' })}><option value="">Choose a department</option>{departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select></Field><Field label="Doctor"><select required value={form.doctor} onChange={(e) => setForm({ ...form, doctor: e.target.value })}><option value="">Choose a doctor</option>{filteredDoctors.map((d) => <option key={d.id} value={d.id}>{d.full_name} · {d.specialization}</option>)}</select></Field><Field label="Appointment date"><input type="date" required min={dateToday()} value={form.appointment_date} onChange={(e) => setForm({ ...form, appointment_date: e.target.value, start_time: '' })} /></Field><Field label="Available time"><select required value={form.start_time} onChange={(e) => setForm({ ...form, start_time: e.target.value })}><option value="">{slots.length ? 'Choose a time slot' : 'Select doctor and date first'}</option>{slots.map((s) => <option key={s.start_time} value={s.start_time}>{s.start_time} – {s.end_time}</option>)}</select></Field><Field label="Reason for visit"><textarea rows="2" value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} placeholder="Optional" /></Field>{error && <div className="inline-error">{error}</div>}<div className="modal-actions"><button type="button" className="button button-quiet" onClick={onClose}>Cancel</button><button className="button button-primary" disabled={busy || !slots.length}>{busy ? 'Booking…' : 'Confirm appointment'}</button></div></form></section></div>
}

function BookingModal({ departments, doctors, onClose, onBooked }) {
  const [form, setForm] = useState({ department: '', doctor: '', appointment_date: '', start_time: '', reason: '' })
  const [slots, setSlots] = useState([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const filteredDoctors = doctors.filter((doctor) => !form.department || String(doctor.department) === String(form.department))

  useEffect(() => {
    if (!form.doctor || !form.appointment_date) { setSlots([]); setError(''); return }
    doctorService.slots(form.doctor, form.appointment_date)
      .then((data) => {
        setSlots(data.slots || [])
        setError(data.slots?.length ? '' : `${data.availability_explanation || 'No appointment slots are available.'}${data.next_available_slot ? ` Next available: ${data.next_available_slot.date} at ${formatTime12Hour(data.next_available_slot.start_time)}.` : ''}`)
      })
      .catch((requestError) => setError(requestError.message))
  }, [form.doctor, form.appointment_date])

  async function submit(event) {
    event.preventDefault(); setBusy(true); setError('')
    try {
      const appointment = await appointmentService.book({ doctor: form.doctor, appointment_date: form.appointment_date, start_time: form.start_time, reason: form.reason })
      onBooked(appointment.booking_number)
    } catch (requestError) { setError(requestError.message) }
    finally { setBusy(false) }
  }

  return <div className="modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && onClose()}><section className="modal-card"><div className="modal-head"><div><span className="eyebrow">NEW VISIT</span><h3>Book an appointment</h3></div><button className="icon-button" onClick={onClose} aria-label="Close"><X size={19} /></button></div><form onSubmit={submit} className="form-stack">
    <Field label="Department"><select required value={form.department} onChange={(event) => setForm({ ...form, department: event.target.value, doctor: '', start_time: '' })}><option value="">Choose a department</option>{departments.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></Field>
    <Field label="Doctor"><select required value={form.doctor} onChange={(event) => setForm({ ...form, doctor: event.target.value, start_time: '' })}><option value="">Choose a doctor</option>{filteredDoctors.map((item) => <option key={item.id} value={item.id}>{item.full_name} · {item.specialization}</option>)}</select></Field>
    <Field label="Appointment date"><input type="date" required min={dateToday()} value={form.appointment_date} onChange={(event) => setForm({ ...form, appointment_date: event.target.value, start_time: '' })} />{form.appointment_date && <small className="field-hint">{formatDateReadable(form.appointment_date)}</small>}</Field>
    <Field label="Available time"><select required value={form.start_time} onChange={(event) => setForm({ ...form, start_time: event.target.value })}><option value="">{slots.length ? 'Choose a time slot' : 'Select doctor and date first'}</option>{slots.map((item) => <option key={item.start_time} value={item.start_time}>{formatTime12Hour(item.start_time)} – {formatTime12Hour(item.end_time)}</option>)}</select></Field>
    <Field label="Reason for visit"><textarea rows="2" value={form.reason} onChange={(event) => setForm({ ...form, reason: event.target.value })} placeholder="Optional" /></Field>
    {error && <div className="inline-error">{error}</div>}<div className="modal-actions"><button type="button" className="button button-quiet" onClick={onClose}>Cancel</button><button className="button button-primary" disabled={busy || !slots.length}>{busy ? 'Booking…' : 'Confirm appointment'}</button></div>
  </form></section></div>
}

function RescheduleModal({ appointment, doctors, onClose, onRescheduled }) {
  const [form, setForm] = useState({
    new_doctor: appointment.doctor ? String(appointment.doctor) : '',
    new_date: appointment.appointment_date || '',
    new_start_time: '',
    reason: '',
  })
  const [slots, setSlots] = useState([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const departmentDoctors = doctors.filter((doctor) => !appointment.department || String(doctor.department) === String(appointment.department))
  const doctorOptions = departmentDoctors.length ? departmentDoctors : doctors

  useEffect(() => {
    if (!form.new_doctor || !form.new_date) { setSlots([]); setError(''); return }
    doctorService.slots(form.new_doctor, form.new_date)
      .then((data) => {
        const list = data.slots || []
        setSlots(list)
        setError(list.length ? '' : `${data.availability_explanation || 'No appointment slots are available.'}${data.next_available_slot ? ` Next available: ${formatDateReadable(data.next_available_slot.date)} at ${formatTime12Hour(data.next_available_slot.start_time)}.` : ''}`)
      })
      .catch((requestError) => { setSlots([]); setError(requestError.message) })
  }, [form.new_doctor, form.new_date])

  async function submit(event) {
    event.preventDefault(); setBusy(true); setError('')
    try {
      const updated = await appointmentService.reschedule(appointment.id, {
        new_doctor: form.new_doctor || appointment.doctor,
        new_date: form.new_date,
        new_start_time: form.new_start_time,
        reason: form.reason,
      })
      onRescheduled(updated.booking_number)
    } catch (requestError) { setError(requestError.message) }
    finally { setBusy(false) }
  }

  return <div className="modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && onClose()}><section className="modal-card"><div className="modal-head"><div><span className="eyebrow">RESCHEDULE VISIT</span><h3>Reschedule {appointment.reference_number}</h3><small>Current: {formatDateReadable(appointment.appointment_date)} · {formatTime12Hour(appointment.start_time)} – {formatTime12Hour(appointment.end_time)}</small></div><button className="icon-button" onClick={onClose} aria-label="Close"><X size={19} /></button></div><form onSubmit={submit} className="form-stack">
    <Field label="Doctor"><select required value={form.new_doctor} onChange={(event) => setForm({ ...form, new_doctor: event.target.value, new_start_time: '' })}><option value="">Choose a doctor</option>{doctorOptions.map((item) => <option key={item.id} value={item.id}>{item.full_name} · {item.specialization}</option>)}</select></Field>
    <Field label="New appointment date"><input type="date" required min={dateToday()} value={form.new_date} onChange={(event) => setForm({ ...form, new_date: event.target.value, new_start_time: '' })} />{form.new_date && <small className="field-hint">{formatDateReadable(form.new_date)}</small>}</Field>
    <Field label="Available time slot"><select required value={form.new_start_time} onChange={(event) => setForm({ ...form, new_start_time: event.target.value })}><option value="">{slots.length ? 'Choose a time slot' : 'Select doctor and date first'}</option>{slots.map((item) => <option key={item.start_time} value={item.start_time}>{formatTime12Hour(item.start_time)} – {formatTime12Hour(item.end_time)}</option>)}</select></Field>
    <Field label="Reason for rescheduling"><textarea rows="2" value={form.reason} onChange={(event) => setForm({ ...form, reason: event.target.value })} placeholder="Optional" /></Field>
    {error && <div className="inline-error">{error}</div>}<div className="modal-actions"><button type="button" className="button button-quiet" onClick={onClose}>Cancel</button><button className="button button-primary" disabled={busy || !slots.length || !form.new_start_time}>{busy ? 'Rescheduling…' : 'Confirm reschedule'}</button></div>
  </form></section></div>
}

function PublicDoctors() {
  const [rows, setRows] = useState([])
  const [departments, setDepartments] = useState([])
  const [search, setSearch] = useState('')
  const [department, setDepartment] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    Promise.all([
      doctorService.list({}, true),
      departmentService.publicList()
    ]).then(([doctorData, departmentData]) => {
      if (!active) return
      setRows(results(doctorData))
      setDepartments(results(departmentData))
    }).catch((err) => {
      if (active) setError(err.message || 'Unable to load the doctor directory.')
    }).finally(() => {
      if (active) setLoading(false)
    })
    return () => { active = false }
  }, [])

  const filteredDoctors = useMemo(() => {
    const term = search.trim().toLowerCase()
    return rows.filter((doctor) => {
      const matchesDepartment = !department || String(doctor.department) === String(department)
      const matchesSearch = !term || [
        doctor.full_name,
        doctor.specialization,
        doctor.qualification,
        doctor.department_name
      ].some((value) => String(value || '').toLowerCase().includes(term))
      return matchesDepartment && matchesSearch
    })
  }, [rows, search, department])

  return (
    <main className="page-content public-doctors-page">
      <PageHeading
        eyebrow="OUR MEDICAL TEAM"
        title="Meet Our Specialists"
        subtitle="Find the right care with MediCare’s doctors. Explore specialties, departments and qualifications."
      />
      <section className="doctor-directory-toolbar" aria-label="Search and filter doctors">
        <input
          className="search-input"
          type="search"
          placeholder="Search by doctor, specialty or qualification"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
        <select value={department} onChange={(event) => setDepartment(event.target.value)}>
          <option value="">All departments</option>
          {departments.map((item) => (
            <option key={item.id} value={item.id}>{item.name}</option>
          ))}
        </select>
      </section>
      {!loading && !error && <div className="doctor-results-info"><span>{filteredDoctors.length} specialist{filteredDoctors.length === 1 ? '' : 's'} found</span><span>Explore care by specialty or department</span></div>}
      {error && <ErrorPanel message={error} />}
      {loading ? (
        <section className="panel"><Empty text="Loading doctors…" /></section>
      ) : filteredDoctors.length ? (
        <div className="doctor-grid">
          {filteredDoctors.map((doctor) => (
            <DoctorCard key={doctor.id} doctor={doctor} date="" />
          ))}
        </div>
      ) : (
        <section className="panel"><Empty text="No doctors match your search." /></section>
      )}
    </main>
  )
}

function Doctors({ user, onToast }) {
  const [rows, setRows] = useState([])
  const [departments, setDepartments] = useState([])
  const [search, setSearch] = useState('')
  const [dept, setDept] = useState('')
  const [date, setDate] = useState('')
  const [loading, setLoading] = useState(true)
  const [editing, setEditing] = useState(null)
  const [showForm, setShowForm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [doctorPicture, setDoctorPicture] = useState(null)
  const [doctorPicturePreview, setDoctorPicturePreview] = useState('')

  const [form, setForm] = useState({
    email: '', password: '', full_name: '', phone: '',
    department: '', specialization: '', qualification: '',
    license_number: '', consultation_duration_minutes: 15,
    bio: '', is_available: true
  })

  const isAdmin = user.primary_role === 'ADMIN'

  const loadDoctors = useCallback(async () => {
    setLoading(true)
    try {
      const data = await doctorService.list(
        { search: search.trim(), department: dept },
        !isAdmin
      )
      setRows(results(data))
    } catch (error) {
      setRows([])
      onToast(error.message)
    } finally {
      setLoading(false)
    }
  }, [search, dept, isAdmin, onToast])

  useEffect(() => {
    loadDoctors()
  }, [loadDoctors])

  useEffect(() => {
    departmentService.publicList()
      .then(data => setDepartments(results(data)))
      .catch(error => onToast(error.message))
  }, [onToast])

  const filteredDoctors = useMemo(() => {
    const term = search.trim().toLowerCase()

    return rows.filter(doctor => {
      const departmentMatches = !dept ||
        String(doctor.department) === String(dept)

      const searchMatches = !term ||
        [
          doctor.full_name,
          doctor.specialization,
          doctor.qualification,
          doctor.department_name
        ].some(value => String(value || '').toLowerCase().includes(term))

      return departmentMatches && searchMatches
    })
  }, [rows, search, dept])

  function reset() {
    setEditing(null)
    setShowForm(false)
    setDoctorPicture(null)
    setDoctorPicturePreview('')
    setForm({
      email: '', password: '', full_name: '', phone: '',
      department: '', specialization: '', qualification: '',
      license_number: '', consultation_duration_minutes: 15,
      bio: '', is_available: true
    })
  }

  function edit(doctor) {
    setEditing(doctor.id)
    setShowForm(true)
    setDoctorPicture(null)
    setDoctorPicturePreview(doctor.profile_picture ? mediaUrl(doctor.profile_picture) : '')
    setForm({
      email: doctor.email || doctor.user?.email || '',
      password: '',
      full_name: doctor.full_name || '',
      phone: doctor.phone || doctor.user?.phone || '',
      department: doctor.department || '',
      specialization: doctor.specialization || '',
      qualification: doctor.qualification || '',
      license_number: doctor.license_number || '',
      consultation_duration_minutes: doctor.consultation_duration_minutes || 15,
      bio: doctor.bio || '',
      is_available: doctor.is_available ?? true
    })
  }

  async function saveDoctor(event) {
    event.preventDefault()
    setBusy(true)

    try {
      const payload = {
        full_name: form.full_name,
        email: form.email,
        phone: form.phone,
        department: form.department,
        specialization: form.specialization,
        qualification: form.qualification,
        license_number: form.license_number,
        consultation_duration_minutes: Number(form.consultation_duration_minutes),
        bio: form.bio,
        is_available: form.is_available
      }

      if (editing) {
        if (doctorPicture) {
          const multipart = new FormData()
          Object.entries(payload).forEach(([key, value]) => multipart.append(key, value))
          multipart.append('profile_picture', doctorPicture)
          await doctorService.patch(editing, multipart)
        } else {
          await doctorService.patch(editing, payload)
        }
      } else {
        const account = {
          ...form,
          consultation_duration_minutes: Number(form.consultation_duration_minutes)
        }
        if (doctorPicture) {
          const multipart = new FormData()
          Object.entries(account).forEach(([key, value]) => multipart.append(key, value))
          multipart.append('profile_picture', doctorPicture)
          await doctorService.create(multipart)
        } else {
          await doctorService.create(account)
        }
      }

      onToast(editing ? 'Doctor profile updated.' : 'Doctor account created.')
      reset()
      await loadDoctors()
    } catch (error) {
      onToast(error.message)
    } finally {
      setBusy(false)
    }
  }

  async function deactivate(doctor) {
    if (!window.confirm(`Deactivate ${doctor.full_name}?`)) return

    try {
      await doctorService.deactivate(doctor.id)
      onToast('Doctor deactivated.')
      await loadDoctors()
    } catch (error) {
      onToast(error.message)
    }
  }

  return (
    <>
      <PageHeading
        eyebrow="MEET OUR MEDICAL TEAM"
        title="Our Doctors"
        subtitle="Find experienced medical professionals and explore their qualifications and departments."
        actions={isAdmin &&
          <button className="button button-primary" onClick={() => {
            reset()
            setShowForm(true)
          }}>
            + Add doctor
          </button>
        }
      />

      {showForm && isAdmin && (
        <section className="panel">
          <div className="panel-head">
            <h3>{editing ? 'Update doctor profile' : 'Create doctor account'}</h3>
            <button className="text-button" onClick={reset}>Close</button>
          </div>

          <form onSubmit={saveDoctor} className="form-grid">
            <>
              <Field label="Full name">
                <input required value={form.full_name}
                  onChange={e => setForm({ ...form, full_name: e.target.value })} />
              </Field>
              <Field label="Email">
                <input required type="email" value={form.email}
                  onChange={e => setForm({ ...form, email: e.target.value })} />
              </Field>
              {!editing && <Field label="Temporary password">
                <PasswordInput label="Temporary password" required minLength="8" autoComplete="new-password" value={form.password}
                  onChange={e => setForm({ ...form, password: e.target.value })} />
              </Field>}
              <Field label="Phone">
                <input value={form.phone}
                  onChange={e => setForm({ ...form, phone: e.target.value })} />
              </Field>
              <Field label="Profile image (JPG, PNG, or WebP)">
                <input type="file" accept="image/jpeg,image/png,image/webp" onChange={event => {
                  const file = event.target.files?.[0]
                  setDoctorPicture(null)
                  if (!file) return
                  if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) { onToast('Choose a JPG, PNG, or WebP image.'); return }
                  if (file.size > 2 * 1024 * 1024) { onToast('Image must be 2 MB or smaller.'); return }
                  setDoctorPicture(file)
                  setDoctorPicturePreview(URL.createObjectURL(file))
                }} />
                {doctorPicturePreview && <img className="doctor-upload-preview" src={doctorPicturePreview} alt="Doctor photo preview" />}
              </Field>
              <Field label="License number">
                <input required value={form.license_number}
                  onChange={e => setForm({ ...form, license_number: e.target.value })} />
              </Field>
            </>

            <Field label="Department">
              <select required value={form.department}
                onChange={e => setForm({ ...form, department: e.target.value })}>
                <option value="">Choose department</option>
                {departments.map(d =>
                  <option key={d.id} value={d.id}>{d.name}</option>
                )}
              </select>
            </Field>

            <Field label="Specialization">
              <input required value={form.specialization}
                onChange={e => setForm({ ...form, specialization: e.target.value })} />
            </Field>

            <Field label="Qualification">
              <input required value={form.qualification}
                onChange={e => setForm({ ...form, qualification: e.target.value })} />
            </Field>

            <Field label="Consultation duration (minutes)">
              <input type="number" min="5" max="180"
                value={form.consultation_duration_minutes}
                onChange={e => setForm({ ...form, consultation_duration_minutes: e.target.value })} />
            </Field>

            <Field label="Doctor biography" wide>
              <textarea rows="3" value={form.bio}
                onChange={e => setForm({ ...form, bio: e.target.value })} />
            </Field>

            {editing && (
              <Field label="Availability">
                <select value={String(form.is_available)}
                  onChange={e => setForm({ ...form, is_available: e.target.value === 'true' })}>
                  <option value="true">Available</option>
                  <option value="false">Unavailable</option>
                </select>
              </Field>
            )}

            <div className="form-footer">
              <span />
              <button type="button" className="button button-quiet" onClick={reset}>
                Cancel
              </button>
              <button disabled={busy} className="button button-primary">
                {busy ? 'Saving…' : editing ? 'Save changes' : 'Create doctor'}
              </button>
            </div>
          </form>
        </section>
      )}

      <section className="doctor-directory-toolbar">
        <div>
          <span className="eyebrow">DOCTOR DIRECTORY</span>
          <h3>Find the right specialist</h3>
        </div>

        <div className="doctor-filters">
          <input
            className="search-input"
            value={search}
            onChange={e => setSearch(e.target.value)}
            placeholder="Search doctors, specialization..."
          />

          <select value={dept} onChange={e => setDept(e.target.value)}>
            <option value="">All departments</option>
            {departments.map(d =>
              <option key={d.id} value={d.id}>{d.name}</option>
            )}
          </select>

          {user.primary_role === 'PATIENT' && (
            <input type="date" min={dateToday()} value={date}
              onChange={e => setDate(e.target.value)} />
          )}

          <button className="button button-quiet"
            onClick={() => { setSearch(''); setDept(''); setDate('') }}>
            Clear filters
          </button>
        </div>
      </section>

      <div className="doctor-results-info">
        <span><b>{filteredDoctors.length}</b> doctors found</span>
        {dept && <span>Filtered by selected department</span>}
      </div>

      <div className="doctor-grid">
        {filteredDoctors.map(doctor => (
          <div key={doctor.id}>
            <DoctorCard doctor={doctor} date={date} />

            {isAdmin && (
              <div className="row-actions">
                <button className="text-button" onClick={() => edit(doctor)}>Edit</button>
                <button className="text-button danger-text"
                  onClick={() => deactivate(doctor)}>Deactivate</button>
              </div>
            )}
          </div>
        ))}

        {!filteredDoctors.length && (
          <div className="doctor-empty">
            <Stethoscope size={32} />
            <h3>{loading ? 'Loading doctors...' : 'No doctors found'}</h3>
            <p>{loading
              ? 'Fetching the hospital doctor directory.'
              : 'Try changing your search or department filter.'}</p>
          </div>
        )}
      </div>
    </>
  )
}

function DoctorCard({ doctor, date }) {
  const [slots, setSlots] = useState([])
  const [error, setError] = useState('')

  const picture = doctor.profile_picture ||
    doctor.user?.profile_picture ||
    doctor.user_details?.profile_picture

  useEffect(() => {
    let active = true

    if (!date) {
      setSlots([])
      setError('')
      return
    }

    setError('')
    doctorService.slots(doctor.id, date)
      .then(data => {
        if (active) setSlots(data.slots || [])
      })
      .catch(err => {
        if (active) {
          setSlots([])
          setError(err.message)
        }
      })

    return () => { active = false }
  }, [doctor.id, date])

  return (
    <article className="doctor-card">
      <div className="doctor-card-top">
        <div className="doctor-profile-image">
          {picture
            ? <img src={mediaUrl(picture)} alt={doctor.full_name} />
            : <span>{initials(doctor.full_name)}</span>
          }
        </div>

        <span className={`availability ${doctor.is_available ? 'available' : 'unavailable'}`}>
          <i />
          {doctor.is_available ? 'Available' : 'Unavailable'}
        </span>
      </div>

      <div className="doctor-card-content">
        <h3>{doctor.full_name || 'Doctor'}</h3>
        <p className="doctor-specialization">{doctor.specialization || 'Medical specialist'}</p>

        <div className="doctor-info-item">
          <HeartPulse size={15} />
          <span>{doctor.department_name || 'Department not specified'}</span>
        </div>

        <div className="doctor-info-item">
          <ShieldCheck size={15} />
          <span>{doctor.qualification || 'Qualification not provided'}</span>
        </div>

        {doctor.bio && (
          <p className="doctor-bio">{doctor.bio}</p>
        )}

        {date && (
          <div className="doctor-slots">
            <b>Available appointment slots</b>
            {error ? <small>{error}</small> :
              slots.length
                ? slots.map(slot =>
                    <span key={slot.start_time}>
                      {formatTime12Hour(slot.start_time)} – {formatTime12Hour(slot.end_time)}
                    </span>
                  )
                : <small>No available slots for this date.</small>
            }
          </div>
        )}
      </div>
    </article>
  )
}


function Patients({ onToast }) {
  const [rows, setRows] = useState([]); const [query, setQuery] = useState(''); const [loading, setLoading] = useState(true)
  useEffect(() => { setLoading(true); patientService.list({ search: query }).then((d) => setRows(results(d))).catch((e) => { setRows([]); onToast(e.message) }).finally(() => setLoading(false)) }, [query])
  return <><PageHeading eyebrow="PATIENT DIRECTORY" title="Patients" subtitle="Patient records available under your assigned permissions." /><div className="filter-row"><input className="search-input" placeholder="Search patients" value={query} onChange={(e) => setQuery(e.target.value)} /></div><section className="panel"><DataTable headers={['Patient', 'Registration number', 'Email', 'Phone', 'Status']} rows={rows.map((p) => [<b>{p.full_name}</b>, p.registration_number, p.email, p.phone || '—', <Status value={p.is_active ? 'Active' : 'Inactive'} />])} empty={loading ? 'Loading patient records…' : 'No patient records found.'} /></section></>
}

function Departments({ onToast }) {
  const [rows, setRows] = useState([])
  const [editing, setEditing] = useState(null)
  const [form, setForm] = useState({ name: '', code: '', description: '', floor_location: '', is_active: true })
  const [busy, setBusy] = useState(false)
  const load = () => departmentService.list().then((d) => setRows(results(d))).catch((e) => onToast(e.message))
  useEffect(() => { load() }, [])
  function beginEdit(department) { setEditing(department); setForm({ name: department.name, code: department.code, description: department.description || '', floor_location: department.floor_location || '', is_active: department.is_active }) }
  function resetForm() { setEditing(null); setForm({ name: '', code: '', description: '', floor_location: '', is_active: true }) }
  async function save(event) {
    event.preventDefault(); setBusy(true)
    try {
      if (editing) await departmentService.update(editing.id, form)
      else await departmentService.create(form)
      onToast(editing ? 'Department updated.' : 'Department created.'); resetForm(); await load()
    } catch (error) { onToast(error.message) } finally { setBusy(false) }
  }
  async function deactivate(department) {
    if (!window.confirm(`Deactivate ${department.name}?`)) return
    try { await departmentService.deactivate(department.id); onToast('Department deactivated.'); await load() } catch (error) { onToast(error.message) }
  }
  return <><PageHeading eyebrow="HOSPITAL DIRECTORY" title="Departments" subtitle="Manage active hospital departments." /><section className="panel department-editor"><div className="panel-head"><div><span className="eyebrow">{editing ? 'EDIT DEPARTMENT' : 'NEW DEPARTMENT'}</span><h3>{editing ? editing.name : 'Add a department'}</h3></div></div><form onSubmit={save} className="form-grid"><Field label="Name"><input required maxLength="120" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field><Field label="Code"><input required maxLength="20" value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })} /></Field><Field label="Location"><input value={form.floor_location} onChange={(e) => setForm({ ...form, floor_location: e.target.value })} /></Field><Field label="Description"><input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></Field><div className="form-footer"><span />{editing && <button type="button" className="button button-quiet" onClick={resetForm}>Cancel edit</button>}<button disabled={busy} className="button button-primary">{busy ? 'Saving…' : editing ? 'Save changes' : 'Create department'}</button></div></form></section><section className="panel"><DataTable headers={['Department', 'Code', 'Location', 'Description', 'Status', 'Actions']} rows={rows.map((d) => [<b>{d.name}</b>, d.code, d.floor_location || '—', d.description || '—', <Status value={d.is_active ? 'Active' : 'Inactive'} />, <span className="row-actions"><button className="text-button" onClick={() => beginEdit(d)}>Edit</button>{d.is_active && <button className="text-button danger-text" onClick={() => deactivate(d)}>Deactivate</button>}</span>])} empty="No departments found." /></section></>
}

function Reports({ onToast }) {
  const [date, setDate] = useState(dateToday()); const [data, setData] = useState(null); const [loading, setLoading] = useState(false)
  const load = useCallback(() => { setLoading(true); reportService.daily(date).then(setData).catch((e) => onToast(e.message)).finally(() => setLoading(false)) }, [date])
  useEffect(() => { load() }, [load])
  async function download(format) { try { const blob = await reportService.exportDaily(date, format); const href = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = href; a.download = `medicare-report-${date}.${format === 'excel' ? 'xlsx' : 'pdf'}`; a.click(); URL.revokeObjectURL(href) } catch (e) { onToast(e.message) } }
  return <><PageHeading eyebrow="HOSPITAL INSIGHTS" title="Daily reports" subtitle="Review appointment activity by doctor and department." actions={<div className="export-actions"><button className="button button-outline" onClick={() => download('pdf')}>↓ PDF</button><button className="button button-primary" onClick={() => download('excel')}>↓ Excel</button></div>} /><div className="filter-row"><label className="filter-label">Report date<input type="date" value={date} onChange={(e) => setDate(e.target.value)} /></label><span className="count-pill">{loading ? 'Loading report…' : data?.date || date}</span></div><div className="report-sections"><section className="panel"><div className="panel-head"><div><span className="eyebrow">CLINICAL TEAMS</span><h3>Doctor-wise activity</h3></div></div><DataTable headers={['Doctor', 'Department', 'Total', 'Booked', 'Confirmed', 'Completed', 'Cancelled']} rows={(data?.doctor_wise || []).map((r) => [<b>{r.doctor_name}</b>, r.department_name, r.total, r.booked, r.confirmed, r.completed, r.cancelled])} empty="No doctor activity for this date." /></section><section className="panel"><div className="panel-head"><div><span className="eyebrow">SERVICE LINES</span><h3>Department-wise activity</h3></div></div><DataTable headers={['Department', 'Code', 'Total', 'Booked', 'Confirmed', 'Completed', 'Cancelled']} rows={(data?.department_wise || []).map((r) => [<b>{r.department_name}</b>, r.department_code, r.total, r.booked, r.confirmed, r.completed, r.cancelled])} empty="No department activity for this date." /></section></div></>
}

function OPPaymentReports({ onToast }) {
  const today = dateToday()
  const [startDate, setStartDate] = useState(`${today.slice(0, 8)}01`)
  const [endDate, setEndDate] = useState(today)
  const [report, setReport] = useState(null)
  useEffect(() => {
    reportService.opPayments({ start_date: startDate, end_date: endDate })
      .then(setReport).catch((error) => onToast(error.message))
  }, [startDate, endDate, onToast])
  return <section className="panel op-report-panel"><div className="panel-head"><div><span className="eyebrow">REVENUE</span><h3>OP payment collections</h3></div></div>
    <div className="filter-row op-report-filters"><label className="filter-label">From<input type="date" value={startDate} onChange={(event) => setStartDate(event.target.value)} /></label><label className="filter-label">To<input type="date" value={endDate} onChange={(event) => setEndDate(event.target.value)} /></label></div>
    <div className="stat-grid op-report-totals">{[['Initial fees', report?.collections?.initial], ['Renewals', report?.collections?.renewal], ['Cash', report?.collections?.cash], ['Online', report?.collections?.online], ['Pending', report?.pending_amount], ['Failed', report?.failed_amount]].map(([label, amount]) => <div className="profile-detail" key={label}><small>{label}</small><b>₹{Number(amount || 0).toFixed(2)}</b></div>)}</div>
    <DataTable headers={['Patient', 'Type', 'Amount', 'Status', 'Method', 'Reference', 'Created', 'Paid at', 'Recorded by']} rows={(report?.payments || []).map((payment) => [payment.patient_name, payment.payment_type, `₹${Number(payment.amount).toFixed(2)}`, <Status value={payment.status} />, payment.method || '—', payment.reference, new Date(payment.created_at).toLocaleString(), payment.paid_at ? new Date(payment.paid_at).toLocaleString() : '—', payment.recorded_by || 'Online / pending'])} empty="No OP payments in this date range." />
  </section>
}

function Profile({ user, onUser, onToast, onPasswordChanged }) {
  const [profile, setProfile] = useState(null)
  const [form, setForm] = useState({ full_name: '', phone: '' })
  const [roleForm, setRoleForm] = useState({})
  const [editing, setEditing] = useState(false)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [picture, setPicture] = useState(null)
  const [preview, setPreview] = useState('')
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [passwordStep, setPasswordStep] = useState('idle')
  const [passwordOtp, setPasswordOtp] = useState('')
  const [passwordResetToken, setPasswordResetToken] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [passwordBusy, setPasswordBusy] = useState(false)
  const [passwordMessage, setPasswordMessage] = useState('')
  const [passwordError, setPasswordError] = useState('')
  useEffect(() => {
    let active = true
    profileService.current().then((data) => {
      if (!active) return
      setProfile(data); setForm({ full_name: data.full_name || '', phone: data.phone || '' }); setRoleForm(data.role_details || {})
      setPreview(data.profile_picture ? mediaUrl(data.profile_picture) : '')
    }).catch((e) => { if (active) setError(e.message) }).finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [])
  useEffect(() => () => { if (preview.startsWith('blob:')) URL.revokeObjectURL(preview) }, [preview])
  function cancel() {
    setForm({ full_name: profile?.full_name || user.full_name || '', phone: profile?.phone || user.phone || '' }); setRoleForm(profile?.role_details || {}); setPicture(null)
    setPreview(profile?.profile_picture ? mediaUrl(profile.profile_picture) : ''); setEditing(false); setError(''); setMessage('')
  }
  function choosePicture(file) {
    setError(''); setMessage(''); setPicture(null)
    if (!file) return
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) { setError('Choose a JPG, PNG, or WebP image.'); return }
    if (file.size > 2 * 1024 * 1024) { setError('Image must be 2 MB or smaller.'); return }
    setPicture(file); setPreview(URL.createObjectURL(file))
  }
  async function save(event) {
    event.preventDefault(); setSaving(true); setError(''); setMessage('')
    try {
      const editableRoleKeys = user.primary_role === 'PATIENT'
        ? ['date_of_birth', 'gender', 'blood_group', 'address', 'emergency_contact_name', 'emergency_contact_phone', 'allergies']
        : user.primary_role === 'DOCTOR'
          ? ['specialization', 'qualification', 'consultation_duration_minutes', 'bio', 'is_available']
          : user.primary_role === 'STAFF' ? ['shift'] : []
      const detailsPayload = Object.fromEntries(Object.entries(roleForm).filter(([key]) => editableRoleKeys.includes(key)))
      let body = { ...form, ...detailsPayload }
      if (picture) { body = new FormData(); Object.entries({ ...form, ...detailsPayload }).forEach(([key, value]) => { if (value !== null && value !== undefined) body.append(key, value) }); body.append('profile_picture', picture) }
      const updated = await profileService.update(body)
      setProfile(updated); setForm({ full_name: updated.full_name || '', phone: updated.phone || '' }); setRoleForm(updated.role_details || {}); setPicture(null)
      setPreview(updated.profile_picture ? mediaUrl(updated.profile_picture) : ''); setEditing(false); onUser(updated); setMessage('Profile changes saved.')
    } catch (e) { setError(e.message) } finally { setSaving(false) }
  }
  async function requestPasswordOtp() {
    setPasswordBusy(true); setPasswordError(''); setPasswordMessage('')
    try {
      const result = await authService.requestChangePasswordOtp()
      setPasswordStep('verify'); setPasswordOtp('')
      setPasswordMessage(`${result.message} (${result.email || profile?.email || user.email})`)
    } catch (e) { setPasswordError(e.message) } finally { setPasswordBusy(false) }
  }
  async function verifyPasswordOtp(event) {
    event.preventDefault(); setPasswordBusy(true); setPasswordError(''); setPasswordMessage('')
    try {
      const result = await authService.verifyChangePasswordOtp(passwordOtp)
      setPasswordResetToken(result.reset_token); setPasswordStep('set')
      setPasswordMessage('Code verified. Choose a new password.')
    } catch (e) { setPasswordError(e.message) } finally { setPasswordBusy(false) }
  }
  async function saveNewPassword(event) {
    event.preventDefault(); setPasswordError(''); setPasswordMessage('')
    if (newPassword !== confirmPassword) { setPasswordError('New password and confirm password do not match.'); return }
    setPasswordBusy(true)
    try {
      await authService.confirmChangePassword({ reset_token: passwordResetToken, new_password: newPassword, confirm_password: confirmPassword })
      onPasswordChanged()
    } catch (e) { setPasswordError(e.message) } finally { setPasswordBusy(false) }
  }
  const details = profile?.role_details || {}
  const roleFields = user.primary_role === 'PATIENT'
    ? [['Registration number', 'registration_number', 'read'], ['Date of birth', 'date_of_birth', 'date'], ['Gender', 'gender', 'gender'], ['Blood group', 'blood_group', 'text'], ['Address', 'address', 'textarea'], ['Emergency contact name', 'emergency_contact_name', 'text'], ['Emergency contact phone', 'emergency_contact_phone', 'text'], ['Allergies', 'allergies', 'textarea']]
    : user.primary_role === 'DOCTOR'
      ? [['Department', 'department', 'read'], ['License number', 'license_number', 'read'], ['Specialization', 'specialization', 'text'], ['Qualification', 'qualification', 'text'], ['Consultation duration (minutes)', 'consultation_duration_minutes', 'number'], ['About', 'bio', 'textarea'], ['Available for appointments', 'is_available', 'boolean']]
      : user.primary_role === 'STAFF'
        ? [['Staff subtype', 'staff_subtype', 'read'], ['Employee code', 'employee_code', 'read'], ['Department', 'department', 'read'], ['Shift', 'shift', 'text'], ['Notes', 'notes', 'read'], ['Profile status', 'profile_active', 'read']]
        : [['Account status', 'account_status', 'read'], ['Email verified', 'email_verified', 'read']]
  if (loading) return <><PageHeading eyebrow="PERSONAL DETAILS" title="My profile" subtitle="Loading your profile…" /><section className="panel profile-panel"><div className="profile-loading">Loading profile details…</div></section></>
  return <><PageHeading eyebrow="PERSONAL DETAILS" title="My profile" subtitle="Review your account information and update your personal details." actions={!editing && <button className="button button-primary" onClick={() => { setEditing(true); setMessage('') }}>Edit profile</button>} />
    <form onSubmit={save} className="panel profile-panel"><div className="profile-identity"><div className="profile-photo-wrap">{preview ? <img className="profile-photo" src={preview} alt="Profile preview" /> : <span className="profile-photo profile-photo-fallback">{initials(profile?.full_name || user.full_name)}</span>}{editing && <label className="button button-outline profile-upload">Change picture<input type="file" accept="image/jpeg,image/png,image/webp" onChange={(e) => choosePicture(e.target.files?.[0])} /></label>}</div><div><span className="eyebrow">{roleLabel(user.primary_role, user.staff_subtype)}</span><h2>{profile?.full_name || user.full_name}</h2><p>{profile?.email || user.email}</p></div></div>
      <div className="profile-section"><h3>Personal information</h3><div className="form-grid profile-fields"><Field label="Full name"><input required maxLength="150" disabled={!editing} value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></Field><Field label="Email address"><input readOnly value={profile?.email || user.email} /></Field><Field label="Phone number"><input maxLength="20" disabled={!editing} value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} /></Field></div></div>
      <div className="profile-section"><h3>{user.primary_role === 'PATIENT' ? 'Patient details' : user.primary_role === 'DOCTOR' ? 'Doctor details' : user.primary_role === 'STAFF' ? 'Staff details' : 'Administrator account'}</h3><div className="profile-detail-grid">{roleFields.map(([label, key, type]) => { const value = key === 'registration_number' ? profile?.registration_number : key === 'staff_subtype' ? profile?.staff_subtype : details[key]; return <div className="profile-detail" key={key}><small>{label}</small>{editing && type !== 'read' ? type === 'textarea' ? <textarea rows="2" value={roleForm[key] || ''} onChange={(e) => setRoleForm({ ...roleForm, [key]: e.target.value })} /> : type === 'gender' ? <select value={roleForm.gender || 'UNSPECIFIED'} onChange={(e) => setRoleForm({ ...roleForm, gender: e.target.value })}>{['FEMALE','MALE','OTHER','UNSPECIFIED'].map((v) => <option key={v} value={v}>{v}</option>)}</select> : type === 'boolean' ? <select value={String(roleForm[key] ?? true)} onChange={(e) => setRoleForm({ ...roleForm, [key]: e.target.value === 'true' })}><option value="true">Yes</option><option value="false">No</option></select> : <input type={type} min={type === 'number' ? 5 : undefined} max={type === 'number' ? 180 : undefined} value={roleForm[key] ?? ''} onChange={(e) => setRoleForm({ ...roleForm, [key]: type === 'number' ? e.target.value : e.target.value })} /> : <span>{typeof value === 'boolean' ? value ? 'Yes' : 'No' : value || '—'}</span>}</div> })}</div></div>
      {error && <div className="inline-error profile-message" role="alert">{error}</div>}{message && <div className="inline-success profile-message" role="status">{message}</div>}
      {editing && <div className="form-footer profile-actions"><span className="muted">Only fields permitted for your role can be changed.</span><span><button type="button" className="button button-quiet" disabled={saving} onClick={cancel}>Cancel</button><button className="button button-primary" disabled={saving}>{saving ? 'Saving…' : 'Save changes'}</button></span></div>}
    </form>
    <section className="panel profile-password-panel">
      <div className="panel-head"><div><span className="eyebrow">ACCOUNT SECURITY</span><h3>Change password</h3></div></div>
      <div className="profile-password-body">
        <p className="muted">A verification code will be sent to <b>{profile?.email || user.email}</b>.</p>
        {passwordStep === 'idle' && <button type="button" className="button button-outline" onClick={requestPasswordOtp} disabled={passwordBusy}>{passwordBusy ? 'Sending code…' : 'Send verification code'}</button>}
        {passwordStep === 'verify' && <form className="form-stack" onSubmit={verifyPasswordOtp}>
          <Field label="Email verification code"><input required inputMode="numeric" pattern="[0-9]{6}" maxLength="6" value={passwordOtp} onChange={(event) => setPasswordOtp(event.target.value.replace(/\D/g, '').slice(0, 6))} autoComplete="one-time-code" /></Field>
          <div className="heading-actions"><button type="submit" className="button button-primary" disabled={passwordBusy || passwordOtp.length !== 6}>{passwordBusy ? 'Verifying…' : 'Verify code'}</button><button type="button" className="button button-outline" onClick={requestPasswordOtp} disabled={passwordBusy}>Resend code</button></div>
        </form>}
        {passwordStep === 'set' && <form className="form-stack" onSubmit={saveNewPassword}>
          <Field label="New password"><PasswordInput label="New password" required minLength="8" autoComplete="new-password" value={newPassword} onChange={(event) => setNewPassword(event.target.value)} /></Field>
          <Field label="Confirm new password"><PasswordInput label="Confirm new password" required minLength="8" autoComplete="new-password" value={confirmPassword} onChange={(event) => setConfirmPassword(event.target.value)} /></Field>
          <button type="submit" className="button button-primary" disabled={passwordBusy}>{passwordBusy ? 'Saving…' : 'Set new password'}</button>
        </form>}
        {passwordError && <div className="inline-error profile-message" role="alert">{passwordError}</div>}
        {passwordMessage && <div className="inline-success profile-message" role="status">{passwordMessage}</div>}
      </div>
    </section></>
}

function mediaUrl(value) { try { return new URL(value, `${new URL(api.base).origin}/`).href } catch { return value } }

function Prescriptions({ user, onToast }) {
  const [rows, setRows] = useState([])
  const [selected, setSelected] = useState(null)
  useEffect(() => { prescriptionService.list().then((d) => setRows(results(d))).catch((e) => onToast(e.message)) }, [])
  const download = async (prescription) => { try { savePdf(await prescriptionService.pdf(prescription.id), `prescription-${prescription.id}.pdf`) } catch (error) { onToast(error.message) } }
  return <><PageHeading eyebrow="MEDICATION PLAN" title={user.primary_role === 'DOCTOR' ? 'Prescription history' : 'My Prescriptions'} subtitle={user.primary_role === 'PATIENT' ? 'Prescriptions shared by your care team.' : 'Prescriptions issued for your consultations.'} /><section className="panel prescription-list-panel"><div className="doctor-table-wrap"><table className="doctor-data-table"><thead><tr><th>Reference</th>{user.primary_role === 'DOCTOR' && <th>Patient</th>}<th>Doctor</th><th>Department</th><th>Consultation date</th><th>Diagnosis</th><th>Status</th><th>Follow-up</th><th>Actions</th></tr></thead><tbody>{rows.map((p) => <tr key={p.id}><td><b>{p.appointment_reference || `RX-${String(p.id).slice(0, 8)}`}</b><small>{String(p.id).slice(0, 8).toUpperCase()}</small></td>{user.primary_role === 'DOCTOR' && <td>{p.patient_is_deleted ? <span className="status status-cancelled">Deleted Patient</span> : (p.patient_name || 'Not recorded')}</td>}<td>{p.doctor_name || 'Not recorded'}</td><td>{p.appointment_department_name || 'Not recorded'}</td><td>{p.consultation_at ? new Date(p.consultation_at).toLocaleDateString() : p.appointment_date || 'Not recorded'}</td><td>{p.diagnosis_summary || 'Not recorded'}</td><td><Status value={p.is_dispensed ? 'Dispensed' : 'Not dispensed'} /></td><td>{p.follow_up_date || 'None scheduled'}</td><td><div className="heading-actions"><button className="text-button" onClick={() => setSelected(p)}>View Prescription</button><button className="text-button" onClick={() => download(p)}>Download PDF</button></div></td></tr>)}</tbody></table></div>{!rows.length && <Empty text="No prescriptions found." />}</section>{selected && <PrescriptionDetails prescription={selected} onClose={() => setSelected(null)} onDownload={() => download(selected)} />}</>
}

function PrescriptionDetails({ prescription: p, onClose, onDownload }) {
  const appointment = p.appointment || {}
  return <div className="modal-backdrop prescription-backdrop"><section className="modal-card prescription-document" id="prescription-document"><header className="prescription-document-head"><span className="eyebrow">MEDICAL RECORD</span><h1>MediCare Hospital</h1><p>Prescription · {p.appointment_reference || `RX-${String(p.id).slice(0, 8)}`}</p></header><div className="prescription-detail-grid"><PrescriptionField label="Prescription reference" value={p.appointment_reference || p.id} /><PrescriptionField label="Consultation date" value={p.consultation_at ? new Date(p.consultation_at).toLocaleString() : 'Not recorded'} /><PrescriptionField label="Patient" value={p.patient_name} /><PrescriptionField label="Registration number" value={p.patient_registration_number} /><PrescriptionField label="Doctor" value={p.doctor_name} /><PrescriptionField label="Department" value={p.appointment_department_name} /></div><PrescriptionSection title="Consultation"><PrescriptionField label="Reason for visit" value={p.reason_for_visit} /><PrescriptionField label="Diagnosis" value={p.diagnosis_summary} /><PrescriptionField label="Clinical observations" value={p.clinical_observations || p.clinical_notes} /><PrescriptionField label="Known allergies" value={p.patient_allergies} /></PrescriptionSection><PrescriptionSection title="Vital signs"><p>Not recorded</p></PrescriptionSection><PrescriptionSection title="Prescribed medicines"><div className="doctor-table-wrap"><table className="doctor-data-table"><thead><tr>{['Medicine','Strength','Dosage','Frequency','Duration','Quantity','Route','Food instructions','Additional instructions'].map((x) => <th key={x}>{x}</th>)}</tr></thead><tbody>{(p.items || []).map((item) => <tr key={item.id}>{[item.medicine_name,item.strength,item.dosage,item.frequency,item.duration_days ? `${item.duration_days} days` : null,item.quantity,item.route,item.food_instruction,item.instructions].map((v, i) => <td key={i}>{v || 'Not recorded'}</td>)}</tr>)}</tbody></table></div>{!p.items?.length && <p>No medicines prescribed.</p>}</PrescriptionSection><PrescriptionSection title="Laboratory tests">{p.lab_tests?.length ? p.lab_tests.map((test) => <p key={test.id}><b>{test.name}</b> · {test.reason || 'Reason not recorded'} · {test.recommended_date || 'Date not recorded'}</p>) : <p>No laboratory tests prescribed.</p>}</PrescriptionSection><PrescriptionSection title="Advice and follow-up"><PrescriptionField label="Medical advice" value={p.doctor_advice} /><PrescriptionField label="Follow-up date" value={p.follow_up_date} /><PrescriptionField label="Instructions" value={p.follow_up_instructions} /></PrescriptionSection><footer className="prescription-signature">Doctor signature <span>{p.doctor_name || 'Not recorded'}</span></footer><div className="modal-actions no-print"><button className="button button-quiet" onClick={onClose}>Close</button><button className="button button-outline" onClick={() => window.print()}>Print</button><button className="button button-primary" onClick={onDownload}>Download PDF</button></div></section></div>
}

function PrescriptionField({ label, value }) { return <div className="prescription-field"><small>{label}</small><b>{value || 'Not recorded'}</b></div> }
function PrescriptionSection({ title, children }) { return <section className="prescription-section"><h2>{title}</h2>{children}</section> }

function savePdf(blob, filename) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url; link.download = filename; link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function Notifications({ onToast }) {
  const [rows, setRows] = useState([])
  const load = () => notificationService.list().then((d) => setRows(results(d))).catch((e) => onToast(e.message))
  useEffect(() => { load() }, [])
  return <><PageHeading eyebrow="UPDATES" title="Notifications" subtitle="Important appointment and hospital updates for your account." actions={<button className="button button-outline" onClick={async () => { try { await notificationService.markAllRead(); onToast('All notifications marked as read.'); load() } catch (e) { onToast(e.message) } }}>Mark all read</button>} /><section className="panel notification-list">{rows.map((n) => <article className={`notification-row ${n.is_read ? '' : 'unread'}`} key={n.id}><span className="notification-symbol"><Activity size={17} /></span><div><b>{n.title}</b><p>{n.message}</p><small>{new Date(n.created_at).toLocaleString()}</small></div>{!n.is_read && <button className="text-button" onClick={async () => { try { await notificationService.markRead(n.id); load() } catch (e) { onToast(e.message) } }}>Mark read</button>}</article>)}{!rows.length && <Empty text="You’re all caught up." />}</section></>
}

function Pharmacy({ user, onToast }) {
  const [summary, setSummary] = useState(null); const [alerts, setAlerts] = useState(null); const [medicines, setMedicines] = useState([])
  const [categories, setCategories] = useState([]); const [form, setForm] = useState({ name: '', generic_name: '', category: '', sku: '', unit: 'tablet', reorder_level: 20 }); const [busy, setBusy] = useState(false)
  const permissions = user.permissions || []
  const canManageMedicine = permissions.includes('pharmacy.medicine.manage')
  const canManageStock = permissions.includes('pharmacy.stock.manage')
  const refreshInventory = async () => {
    const [dashboard, alertData, medicineData] = await Promise.all([pharmacyService.dashboard(), pharmacyService.alerts(), pharmacyService.medicines()])
    setSummary(dashboard); setAlerts(alertData); setMedicines(results(medicineData))
  }
  useEffect(() => {
    Promise.allSettled([pharmacyService.dashboard(), pharmacyService.alerts(), pharmacyService.medicines()]).then(([a,b,c]) => { if (a.status === 'fulfilled') setSummary(a.value); else onToast(a.reason.message); if (b.status === 'fulfilled') setAlerts(b.value); else onToast(b.reason.message); if (c.status === 'fulfilled') setMedicines(results(c.value)); else onToast(c.reason.message) })
    if (canManageMedicine) pharmacyService.categories().then((data) => setCategories(results(data))).catch((error) => onToast(error.message))
  }, [])
  async function createMedicine(event) { event.preventDefault(); setBusy(true); try { await pharmacyService.createMedicine({ ...form, reorder_level: Number(form.reorder_level) }); onToast('Medicine added to catalogue.'); setForm({ name: '', generic_name: '', category: '', sku: '', unit: 'tablet', reorder_level: 20 }); await refreshInventory() } catch (error) { onToast(error.message) } finally { setBusy(false) } }
  return <><PageHeading eyebrow="INVENTORY & DISPENSING" title="Pharmacy" subtitle="Monitor medication inventory and stock alerts." /><div className="stat-grid">{[['Medicines', summary?.total_medicines],['Low stock',summary?.low_stock_count],['Expiring soon',summary?.expiring_soon_count],['Pending prescriptions',summary?.pending_prescriptions_count]].map(([label,value],i) => <Stat key={label} label={label} value={value ?? '—'} icon={Pill} accent={['blue','peach','purple','mint'][i]} foot="Current inventory" />)}</div>{canManageMedicine && <section className="panel"><div className="panel-head"><div><span className="eyebrow">CATALOGUE MANAGEMENT</span><h3>Add medicine</h3></div></div><form className="form-grid" onSubmit={createMedicine}><Field label="Name"><input required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field><Field label="Generic name"><input value={form.generic_name} onChange={(e) => setForm({ ...form, generic_name: e.target.value })} /></Field><Field label="Category"><select required value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}><option value="">Choose category</option>{categories.map((category) => <option key={category.id} value={category.id}>{category.name}</option>)}</select></Field><Field label="SKU"><input required value={form.sku} onChange={(e) => setForm({ ...form, sku: e.target.value })} /></Field><Field label="Unit"><input required value={form.unit} onChange={(e) => setForm({ ...form, unit: e.target.value })} /></Field><Field label="Reorder level"><input type="number" min="0" value={form.reorder_level} onChange={(e) => setForm({ ...form, reorder_level: e.target.value })} /></Field><div className="form-footer"><span /><button disabled={busy || !categories.length} className="button button-primary">{busy ? 'Saving…' : 'Add medicine'}</button></div></form></section>}{canManageStock && <StockPurchaseForm medicines={medicines} onToast={onToast} onSaved={refreshInventory} />}<div className="content-grid"><section className="panel"><div className="panel-head"><div><span className="eyebrow">CATALOGUE</span><h3>Medicine stock</h3></div></div><DataTable headers={['Medicine','SKU','Category','Quantity','Reorder level','Stock']} rows={medicines.map((m) => [<b>{m.name}</b>,m.sku,m.category_name,m.total_quantity,m.reorder_level,<Status value={m.is_low_stock ? 'Low stock' : 'In stock'} />])} empty="No medicine inventory available." /></section><section className="panel"><div className="panel-head"><div><span className="eyebrow">STOCK WATCH</span><h3>Alerts</h3></div></div><div className="alert-stack">{(alerts?.low_stock || []).map((a,i) => <div className="alert-item" key={a.id || i}><span className="alert-dot" /><span><b>{a.name || a.medicine_name || 'Low stock item'}</b><small>{a.total_quantity ?? a.quantity_remaining} units available</small></span></div>)}{!alerts?.low_stock?.length && <Empty text="No low stock alerts." />}</div></section></div></>
}

function StockPurchaseForm({ medicines, onToast, onSaved }) {
  const [form, setForm] = useState({ medicine: '', batch_number: '', expiry_date: '', quantity: 1, unit_cost: '', supplier_name: '', invoice_number: '' }); const [busy, setBusy] = useState(false)
  async function submit(event) { event.preventDefault(); setBusy(true); try { await pharmacyService.recordPurchase({ ...form, quantity: Number(form.quantity) }); onToast('Stock purchase recorded.'); setForm({ medicine: '', batch_number: '', expiry_date: '', quantity: 1, unit_cost: '', supplier_name: '', invoice_number: '' }); await onSaved() } catch (error) { onToast(error.message) } finally { setBusy(false) } }
  return <section className="panel"><div className="panel-head"><div><span className="eyebrow">STOCK INTAKE</span><h3>Record a medicine purchase</h3></div></div><form className="form-grid" onSubmit={submit}><Field label="Medicine"><select required value={form.medicine} onChange={(e) => setForm({ ...form, medicine: e.target.value })}><option value="">Choose medicine</option>{medicines.map((medicine) => <option key={medicine.id} value={medicine.id}>{medicine.name} ({medicine.sku})</option>)}</select></Field><Field label="Batch number"><input required value={form.batch_number} onChange={(e) => setForm({ ...form, batch_number: e.target.value })} /></Field><Field label="Expiry date"><input required type="date" value={form.expiry_date} onChange={(e) => setForm({ ...form, expiry_date: e.target.value })} /></Field><Field label="Quantity"><input required type="number" min="1" value={form.quantity} onChange={(e) => setForm({ ...form, quantity: e.target.value })} /></Field><Field label="Unit cost"><input required type="number" min="0" step="0.01" value={form.unit_cost} onChange={(e) => setForm({ ...form, unit_cost: e.target.value })} /></Field><Field label="Supplier"><input required value={form.supplier_name} onChange={(e) => setForm({ ...form, supplier_name: e.target.value })} /></Field><Field label="Invoice number"><input value={form.invoice_number} onChange={(e) => setForm({ ...form, invoice_number: e.target.value })} /></Field><div className="form-footer"><span /><button disabled={busy} className="button button-primary">{busy ? 'Saving…' : 'Record purchase'}</button></div></form></section>
}

function Tasks({ onToast }) {
  const [rows, setRows] = useState([])
  const load = () => staffService.tasks().then((d) => setRows(results(d))).catch((e) => onToast(e.message))
  useEffect(() => { load() }, [])
  return <><PageHeading eyebrow="MY WORK" title="Assigned tasks" subtitle="Work assigned to your staff account." /><section className="panel"><DataTable headers={['Task','Department','Priority','Due date','Status','Action']} rows={rows.map((t) => [<b>{t.title}</b>,t.department_name || '—',t.priority,t.due_at ? new Date(t.due_at).toLocaleDateString() : '—',<Status value={t.status} />,<select value={t.status} onChange={async (e) => { try { await staffService.updateTaskStatus(t.id, e.target.value); onToast('Task status updated.'); load() } catch (err) { onToast(err.message) } }}>{['PENDING','IN_PROGRESS','COMPLETED','CANCELLED'].map((v) => <option key={v}>{v}</option>)}</select>])} empty="No assigned tasks." /></section></>
}

function AdminLeaveManagement({ onToast }) {
  const [rows, setRows] = useState([])
  const [filter, setFilter] = useState('ALL')
  const [loading, setLoading] = useState(true)
  const [busyId, setBusyId] = useState('')

  async function load() {
    setLoading(true)
    try { setRows(results(await doctorService.adminLeaves())) }
    catch (error) { onToast(error.message) }
    finally { setLoading(false) }
  }

  useEffect(() => { load() }, [])

  const filteredRows = rows.filter((row) => {
    if (filter === 'ALL') return true
    if (filter === 'APPROVED') return ['APPROVED', 'AUTO_APPROVED'].includes(row.status)
    return row.status === filter
  })

  async function review(row, approve) {
    const action = approve ? 'approve' : 'reject'
    if (!window.confirm(`Are you sure you want to ${action} Dr. ${row.doctor_name}'s leave request for ${row.start_date} to ${row.end_date}?`)) return
    setBusyId(row.id)
    try {
      await doctorService.reviewLeave(row.id, approve)
      onToast(`Leave request ${approve ? 'approved' : 'rejected'}.`)
      await load()
    } catch (error) { onToast(error.message) }
    finally { setBusyId('') }
  }

  return <>
    <PageHeading eyebrow="DOCTOR LEAVE" title="Leave management" subtitle="Review doctor leave requests and their impact on appointment availability." />
    <div className="filter-row">
      <label className="filter-label" htmlFor="admin-leave-status">Filter by status</label>
      <select id="admin-leave-status" value={filter} onChange={(event) => setFilter(event.target.value)}>
        <option value="ALL">All requests</option>
        <option value="PENDING">Pending</option>
        <option value="APPROVED">Approved</option>
        <option value="REJECTED">Rejected</option>
      </select>
      <span className="count-pill">{filteredRows.length} requests</span>
    </div>
    <section className="panel">
      <div className="panel-head"><div><span className="eyebrow">LEAVE REQUESTS</span><h3>Doctor submissions</h3></div></div>
      {loading ? <Empty text="Loading leave requests…" /> : <DataTable
        headers={['Doctor', 'Start date', 'End date', 'Reason', 'Submitted', 'Status', 'Review']}
        rows={filteredRows.map((row) => [
          <b>{row.doctor_name}</b>,
          row.start_date,
          row.end_date,
          row.reason,
          row.created_at ? new Date(row.created_at).toLocaleString() : '—',
          <Status value={row.status} />,
          row.status === 'PENDING' ? <span className="heading-actions">
            <button className="button button-primary" disabled={busyId === row.id} onClick={() => review(row, true)}>{busyId === row.id ? 'Saving…' : 'Approve'}</button>
            <button className="button button-outline danger-text" disabled={busyId === row.id} onClick={() => review(row, false)}>Reject</button>
          </span> : '—',
        ])}
        empty={filter === 'ALL' ? 'No doctor leave requests yet.' : `No ${filter.toLowerCase()} leave requests.`}
      />}
    </section>
  </>
}

function DoctorLeave({ onToast }) {
  const [rows, setRows] = useState([]); const [form, setForm] = useState({ leave_type: 'NORMAL', start_date: '', end_date: '', reason: '' })
  const load = () => doctorService.ownLeaves().then((d) => setRows(results(d))).catch((e) => onToast(e.message))
  useEffect(() => { load() }, [])
  async function submit(e) { e.preventDefault(); try { const data = await doctorService.applyLeave(form); onToast(`Leave submitted. ${data.affected_appointments_count || 0} appointments affected.`); load() } catch (e) { onToast(e.message) } }
  return <><PageHeading eyebrow="TIME AWAY" title="Leave requests" subtitle="Apply for leave and review its impact on your appointments." /><section className="panel leave-form"><div className="panel-head"><div><span className="eyebrow">NEW REQUEST</span><h3>Apply for leave</h3></div></div><form onSubmit={submit} className="form-grid"><Field label="Leave type"><select value={form.leave_type} onChange={(e) => setForm({ ...form, leave_type: e.target.value })}><option value="NORMAL">Normal leave</option><option value="EMERGENCY">Emergency leave</option></select></Field><Field label="Start date"><input type="date" required value={form.start_date} onChange={(e) => setForm({ ...form, start_date: e.target.value })} /></Field><Field label="End date"><input type="date" required value={form.end_date} onChange={(e) => setForm({ ...form, end_date: e.target.value })} /></Field><Field label="Reason" wide><textarea required rows="2" value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} /></Field><div className="form-footer"><span /> <button className="button button-primary">Submit request</button></div></form></section><section className="panel"><div className="panel-head"><div><span className="eyebrow">HISTORY</span><h3>Previous requests</h3></div></div><DataTable headers={['Type','Start','End','Reason','Status']} rows={rows.map((r) => [r.leave_type,r.start_date,r.end_date,r.reason,<Status value={r.status} />])} empty="No leave requests yet." /></section></>
}

function RolesPermissions({ onToast }) {
  const [roles, setRoles] = useState([]); const [catalog, setCatalog] = useState([]); const [selected, setSelected] = useState(null)
  const [form, setForm] = useState({ name: '', description: '', permissions: [] }); const [creating, setCreating] = useState(false); const [busy, setBusy] = useState(false)
  const load = async () => { const [roleData, permissionData] = await Promise.all([rbacService.roles(), rbacService.catalog()]); setRoles(roleData.results || []); setCatalog(permissionData.results || []) }
  useEffect(() => { load().catch((e) => onToast(e.message)) }, [])
  const grouped = catalog.reduce((items, permission) => { (items[permission.module] ||= []).push(permission); return items }, {})
  const selectedPermissions = creating ? form.permissions : selected?.permissions || []
  const setPermissions = (codes) => creating ? setForm((current) => ({ ...current, permissions: codes })) : setSelected((current) => ({ ...current, permissions: codes }))
  function toggle(code) { const next = new Set(selectedPermissions); next.has(code) ? next.delete(code) : next.add(code); setPermissions([...next]) }
  async function save() {
    setBusy(true)
    try {
      const payload = creating ? form : { name: selected.name, description: selected.description, is_active: selected.is_active, permissions: selected.permissions }
      const result = creating ? await rbacService.createRole(payload) : await rbacService.updateRole(selected.id, payload)
      onToast(creating ? 'Custom role created.' : 'Role updated.'); setCreating(false); setSelected(result); await load()
    } catch (e) { onToast(e.message) } finally { setBusy(false) }
  }
  function selectRole(role) { setCreating(false); setSelected(role) }
  return <><PageHeading eyebrow="HYBRID ROLE-BASED ACCESS" title="Roles & Permissions" subtitle="Manage protected system roles and staff roles using the existing permission catalogue." actions={<button className="button button-primary" onClick={() => { setCreating(true); setSelected(null); setForm({ name: '', description: '', permissions: [] }) }}>Create role</button>} />
    <div className="content-grid roles-layout"><section className="panel"><div className="panel-head"><div><span className="eyebrow">ROLE DIRECTORY</span><h3>Roles</h3></div><span className="count-pill">{roles.length}</span></div><div className="role-list">{roles.map((role) => <button key={role.id} className={`role-list-item ${selected?.id === role.id ? 'selected' : ''}`} onClick={() => selectRole(role)}><span><b>{role.name}</b><small>{role.is_system ? 'Protected system role' : 'Custom staff role'}</small></span><span className="count-pill">{role.user_count} users</span></button>)}</div></section>
      <section className="panel role-detail-panel">{creating || selected ? <><div className="panel-head"><div><span className="eyebrow">{creating ? 'NEW CUSTOM ROLE' : selected.is_system ? 'PROTECTED SYSTEM ROLE' : 'ROLE DETAILS'}</span><h3>{creating ? 'Create role' : selected.name}</h3></div>{selected && !selected.is_system && <button className="button button-outline" disabled={busy} onClick={async () => { try { const updated = await rbacService.updateRole(selected.id, { is_active: !selected.is_active }); setSelected(updated); await load(); onToast(updated.is_active ? 'Role activated.' : 'Role deactivated.') } catch (e) { onToast(e.message) } }}>{selected.is_active ? 'Deactivate' : 'Activate'}</button>}</div>
        {creating ? <div className="form-grid"><Field label="Role name"><input value={form.name} maxLength="100" onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field><Field label="Description"><textarea value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></Field></div> : <div className="role-meta"><div><small>Description</small><b>{selected.description || 'No description provided.'}</b></div><div><small>Status</small><Status value={selected.is_active ? 'Active' : 'Inactive'} /></div><div><small>Assigned users</small><b>{selected.user_count}</b></div><div><small>Assigned permissions</small><b>{selected.permissions?.length || 0}</b></div></div>}
        {selected && <><h4>Users assigned to this role</h4>{selected.assigned_users?.length ? selected.assigned_users.map((assigned) => <p key={assigned.id}>{assigned.full_name} · {assigned.email}</p>) : <p className="muted">No users assigned.</p>}</>}
        <h4>Permissions by module</h4><div className="role-permission-groups">{Object.entries(grouped).map(([module, permissions]) => <section className="role-permission-module" key={module}><h4>{module[0].toUpperCase() + module.slice(1)}</h4>{permissions.map((permission) => { const checked = selectedPermissions.includes(permission.code); const assignable = permission.allowed_roles?.includes('STAFF'); return <label className="role-permission-row" key={permission.code}><input type="checkbox" disabled={!creating && (selected.is_system || !selected.is_active) || !assignable} checked={checked} onChange={() => toggle(permission.code)} /><span><b>{permission.code}</b><small>{permission.name} · {permission.description}</small></span></label> })}</section>)}</div>
        {(creating || !selected?.is_system) && <div className="form-footer"><span>{selected?.is_system ? 'System role permissions are protected.' : 'Only existing staff-assignable permissions can be selected.'}</span><button className="button button-primary" disabled={busy || !selectedPermissions.length || (creating && !form.name.trim())} onClick={save}>{busy ? 'Saving…' : creating ? 'Save role' : 'Save changes'}</button></div>}
      </> : <Empty text="Select a role to review its permissions and assigned users." />}</section></div>
  </>
}

function Rbac() {
  const [rows, setRows] = useState([]); const [module, setModule] = useState('')
  useEffect(() => { rbacService.catalog(module).then((d) => setRows(d.results || [])).catch((e) => console.error(e)) }, [module])
  const modules = [...new Set(rows.map((r) => r.module))]
  return <><PageHeading eyebrow="HYBRID ROLE-BASED ACCESS" title="Permission catalogue" subtitle="Developer-defined permissions available for authorized assignment." /><div className="filter-row"><select value={module} onChange={(e) => setModule(e.target.value)}><option value="">All modules</option>{modules.map((m) => <option key={m}>{m}</option>)}</select></div><section className="panel"><DataTable headers={['Permission','Module','Description','Allowed roles']} rows={rows.map((r) => [<b>{r.code}</b>,r.module,r.description,(r.allowed_roles || []).join(', ')])} empty="Permission catalogue is unavailable." /></section></>
}

function AppointmentsTable({ rows, empty, onCancel, onReschedule, patient, canCheckIn, showReceptionDetails = false, doctor, canPrescribe, onPrescribe, onCheckIn, onUpdateStatus, onPatientHistory, onVisitSummary }) {
  const showActions = patient || canCheckIn || doctor
  return <DataTable headers={['Reference','Booking #','Patient','Doctor','Department','Date & time','Status',...(showActions ? ['Actions'] : [])]} rows={rows.map((a) => {
    const actions = []
    if (patient && ['BOOKED','CONFIRMED','AFFECTED_BY_LEAVE'].includes(a.status) && onReschedule) actions.push(<button key="reschedule" className="text-button" onClick={() => onReschedule(a)}>Reschedule</button>)
    if (patient && ['BOOKED','CONFIRMED'].includes(a.status)) actions.push(<button key="cancel" className="text-button danger-text" onClick={() => onCancel?.(a)}>Cancel</button>)
    if (canCheckIn && ['BOOKED','CONFIRMED'].includes(a.status)) actions.push(<><button key="checkin" className="text-button" onClick={() => onCheckIn?.(a)}>Confirm check-in</button><button key="noshow" className="text-button danger-text" onClick={() => onUpdateStatus?.(a, 'NO_SHOW')}>No show</button></>)
    if (doctor && a.status === 'CHECKED_IN') actions.push(<button key="start" className="text-button" onClick={() => onUpdateStatus?.(a, 'IN_CONSULTATION')}>Start consultation</button>)
    if (doctor && a.status === 'IN_CONSULTATION') actions.push(<button key="complete" className="text-button" onClick={() => onUpdateStatus?.(a, 'COMPLETED')}>Complete visit</button>)
    if (canPrescribe && !a.is_guest && (a.status === 'IN_CONSULTATION' || (a.status === 'COMPLETED' && a.prescription_status === 'PUBLISHED'))) actions.push(<button key="prescription" className="text-button" onClick={() => onPrescribe?.(a)}>{a.prescription_status === 'DRAFT' ? 'Edit draft' : a.prescription_status === 'PUBLISHED' ? 'View / amend prescription' : 'Add prescription'}</button>)
    if (doctor && !a.is_guest) actions.push(<button key="history" className="text-button" onClick={() => onPatientHistory?.(a)}>Patient history</button>)
    if (a.status === 'COMPLETED' && a.visited_at) actions.push(<button key="summary" className="text-button" onClick={() => onVisitSummary?.(a)}>Visit summary PDF</button>)
    const op = a.op_registration
    const patientCell = (canCheckIn || showReceptionDetails) && op ? <div className="reception-patient-op"><b>{a.patient_name}</b><small>Registration: {a.patient_registration_number || '—'}</small><small><b>{op.patient_type_label || 'First-time Patient'}</b> · OP {op.status_label || op.status}</small><small>OP fee ₹{Number(op.current_payment?.amount ?? op.amount_due ?? 150).toFixed(2)} · {op.current_payment?.status || op.payment_status || 'PENDING'} · {op.current_payment?.method || op.payment_method || 'Method pending'}</small><small>Valid {op.valid_from || 'not started'} to {op.valid_through || 'not active'}</small><small>{op.renewal_required ? 'Renewal required' : op.initial_payment_required ? 'Initial payment required' : 'Renewal not due'}</small></div> : (a.patient_is_deleted ? <span className="status status-cancelled">Deleted Patient</span> : a.patient_name)
    return [<b className="ref-code">{a.reference_number}</b>,<b>{a.booking_number}</b>,patientCell,a.doctor_name,a.department_name,<span>{a.appointment_date}<small className="cell-sub">{formatTime12Hour(a.start_time)} – {formatTime12Hour(a.end_time)}</small>{a.queue_number && <small className="cell-sub">Queue #{a.queue_number}</small>}</span>,<Status value={a.status} />,...(showActions ? [actions.length ? <div className="heading-actions">{actions}</div> : '—'] : [])]
  })} empty={empty} />
}

function Stat({ label, value, icon: Icon, accent, foot }) { return <article className="stat-card"><div className={`stat-icon ${accent}`}><Icon size={18} /></div><span className="stat-label">{label}</span><strong>{moneyless(value)}</strong><small>{foot}</small></article> }
function initials(name) { return (name || 'MC').split(' ').slice(0, 2).map((x) => x[0]).join('').toUpperCase() }
function firstName(name) { return (name || 'there').split(' ')[0] }
function roleLabel(role, subtype) { return role === 'STAFF' && subtype ? subtype.replace(/_/g, ' ') : ({ ADMIN: 'Administrator', DOCTOR: 'Doctor', PATIENT: 'Patient', STAFF: 'Hospital staff' }[role] || role) }
function welcomeLine(role) { return ({ ADMIN: 'Your hospital at a glance', DOCTOR: 'Your day in care', PATIENT: 'Your care, all in one place', STAFF: 'Your work, organized' }[role] || 'Your hospital workspace') }
function roleWelcome(user) { return user.primary_role === 'PATIENT' ? `Your patient registration number is ${user.registration_number || 'being prepared'}.` : `Signed in as ${roleLabel(user.primary_role, user.staff_subtype)}. Your workspace is ready.` }

export default App
