import { useEffect, useState } from 'react'
import { CalendarDays, Clock3, Pencil, Plus, RefreshCw, Trash2 } from 'lucide-react'
import { results } from './api.js'
import { appointmentService, doctorService } from './services.js'
import { formatTime12Hour } from './formatters.js'

const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
const blankSchedule = () => ({ start_time: '', end_time: '', break_start_time: '', break_end_time: '', slot_duration_minutes: 15 })
const blankOverride = () => ({ date: '', start_time: '', end_time: '', kind: 'blocked', reason: '' })
const localToday = () => {
  const now = new Date()
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
}
const inputTime = (value) => value?.slice(0, 5) || ''
const displayTime = formatTime12Hour

export default function DoctorSchedule({ onToast }) {
  const [schedules, setSchedules] = useState([])
  const [overrides, setOverrides] = useState([])
  const [appointments, setAppointments] = useState([])
  const [days, setDays] = useState([])
  const [scheduleForm, setScheduleForm] = useState(blankSchedule)
  const [editingSchedule, setEditingSchedule] = useState(null)
  const [overrideForm, setOverrideForm] = useState(blankOverride)
  const [editingOverride, setEditingOverride] = useState(null)
  const [busy, setBusy] = useState(false)
  const [scheduleFormOpen, setScheduleFormOpen] = useState(false)
  const [scheduleLoading, setScheduleLoading] = useState(true)
  const [scheduleStatus, setScheduleStatus] = useState({ kind: '', text: '' })

  async function load() {
    setScheduleLoading(true)
    const [scheduleResult, overrideResult, appointmentResult] = await Promise.allSettled([
      doctorService.ownSchedules(), doctorService.ownOverrides(), appointmentService.list(),
    ])
    if (scheduleResult.status === 'fulfilled') setSchedules(results(scheduleResult.value))
    else setScheduleStatus({ kind: 'error', text: scheduleResult.reason.message })
    if (overrideResult.status === 'fulfilled') setOverrides(results(overrideResult.value))
    else onToast(overrideResult.reason.message)
    if (appointmentResult.status === 'fulfilled') setAppointments(results(appointmentResult.value))
    else onToast(appointmentResult.reason.message)
    setScheduleLoading(false)
  }

  useEffect(() => { load() }, [])

  function resetScheduleForm() {
    setEditingSchedule(null)
    setDays([])
    setScheduleForm(blankSchedule())
    setScheduleFormOpen(false)
    setScheduleStatus({ kind: '', text: '' })
  }

  function editSchedule(row) {
    setEditingSchedule(row.id)
    setScheduleFormOpen(true)
    setScheduleStatus({ kind: '', text: '' })
    setDays([row.day_of_week])
    setScheduleForm({
      start_time: inputTime(row.start_time), end_time: inputTime(row.end_time),
      break_start_time: inputTime(row.break_start_time), break_end_time: inputTime(row.break_end_time),
      slot_duration_minutes: row.slot_duration_minutes || 15,
    })
  }

  async function saveSchedule(event) {
    event.preventDefault()
    setScheduleStatus({ kind: '', text: '' })
    if (!days.length) return setScheduleStatus({ kind: 'error', text: 'Select at least one weekday.' })
    if (scheduleForm.start_time >= scheduleForm.end_time) return setScheduleStatus({ kind: 'error', text: 'End time must be later than start time.' })
    const hasBreakStart = Boolean(scheduleForm.break_start_time)
    const hasBreakEnd = Boolean(scheduleForm.break_end_time)
    if (hasBreakStart !== hasBreakEnd) return setScheduleStatus({ kind: 'error', text: 'Enter both break times or leave both blank.' })
    if (hasBreakStart && (scheduleForm.break_start_time >= scheduleForm.break_end_time
      || scheduleForm.break_start_time < scheduleForm.start_time
      || scheduleForm.break_end_time > scheduleForm.end_time)) {
      return setScheduleStatus({ kind: 'error', text: 'Break times must be ordered and fall within consultation hours.' })
    }
    setBusy(true)
    const payload = {
      ...scheduleForm,
      slot_duration_minutes: Number(scheduleForm.slot_duration_minutes),
      break_start_time: scheduleForm.break_start_time || null,
      break_end_time: scheduleForm.break_end_time || null,
      is_active: editingSchedule ? schedules.find((row) => row.id === editingSchedule)?.is_active ?? true : true,
    }
    try {
      if (editingSchedule) {
        await doctorService.updateOwnSchedule(editingSchedule, { ...payload, day_of_week: days[0] })
        setScheduleStatus({ kind: 'success', text: 'Weekly schedule updated. Existing appointments were preserved.' })
      } else {
        let created = 0
        try {
          for (const day_of_week of days) {
            await doctorService.addOwnSchedule({ ...payload, day_of_week })
            created += 1
          }
        } catch (error) {
          if (created) await load()
          throw new Error(created
            ? `${created} weekday schedule${created === 1 ? '' : 's'} saved; remaining day(s) failed: ${error.message}`
            : error.message)
        }
        setScheduleStatus({ kind: 'success', text: `${created} weekly schedule${created === 1 ? '' : 's'} added. Existing appointments were preserved.` })
      }
      setEditingSchedule(null)
      setDays([])
      setScheduleForm(blankSchedule())
      setScheduleFormOpen(false)
      await load()
    } catch (error) {
      setScheduleStatus({ kind: 'error', text: error.message || 'Could not save the schedule.' })
    }
    finally { setBusy(false) }
  }

  async function deactivateSchedule(row) {
    setScheduleStatus({ kind: '', text: '' })
    setBusy(true)
    try {
      await doctorService.updateOwnSchedule(row.id, { is_active: !row.is_active })
      setScheduleStatus({ kind: 'success', text: row.is_active ? 'Schedule deactivated. Existing appointments remain booked.' : 'Schedule activated.' })
      await load()
    } catch (error) { setScheduleStatus({ kind: 'error', text: error.message || 'Could not update the schedule.' }) }
    finally { setBusy(false) }
  }

  function editOverride(row) {
    setEditingOverride(row.id)
    setOverrideForm({
      date: row.date,
      start_time: inputTime(row.start_time),
      end_time: inputTime(row.end_time),
      kind: row.is_available ? 'extra' : row.start_time ? 'blocked' : 'day',
      reason: row.reason || '',
    })
  }

  async function saveOverride(event) {
    event.preventDefault()
    setBusy(true)
    const fullDay = overrideForm.kind === 'day'
    const payload = {
      date: overrideForm.date,
      start_time: fullDay ? null : overrideForm.start_time,
      end_time: fullDay ? null : overrideForm.end_time,
      is_available: overrideForm.kind === 'extra',
      reason: overrideForm.reason,
    }
    try {
      if (editingOverride) await doctorService.updateOwnOverride(editingOverride, payload)
      else await doctorService.addOwnOverride(payload)
      onToast('Date override saved. Existing appointments remain visible.')
      setEditingOverride(null)
      setOverrideForm(blankOverride())
      await load()
    } catch (error) { onToast(error.message) }
    finally { setBusy(false) }
  }

  async function deleteOverride(id) {
    setBusy(true)
    try { await doctorService.deleteOwnOverride(id); onToast('Date override removed.'); await load() }
    catch (error) { onToast(error.message) }
    finally { setBusy(false) }
  }

  const upcoming = appointments.filter((item) => item.appointment_date >= localToday()
    && !['CANCELLED', 'RESCHEDULED'].includes(item.status))
    .sort((a, b) => `${a.appointment_date} ${a.start_time} ${String(a.booking_number).padStart(8, '0')}`.localeCompare(`${b.appointment_date} ${b.start_time} ${String(b.booking_number).padStart(8, '0')}`))

  return <>
    <div className="page-heading"><div><span className="eyebrow">DOCTOR DASHBOARD</span><h1>Consultation Schedule</h1><p>Manage weekly consultation hours and date-specific changes. Existing bookings are preserved when schedules change.</p></div><button className="button button-outline" type="button" onClick={load} disabled={scheduleLoading}><RefreshCw size={14} /> {scheduleLoading ? 'Refreshing…' : 'Refresh'}</button></div>

    <section className="panel doctor-schedule-panel">
      <div className="panel-head"><div><span className="eyebrow">WEEKLY AVAILABILITY</span><h3>{editingSchedule ? 'Edit schedule' : 'Consultation Schedule'}</h3></div>{!scheduleFormOpen && <button className="button button-primary" type="button" onClick={() => { resetScheduleForm(); setScheduleFormOpen(true) }} disabled={busy}><Plus size={14} /> Add Schedule</button>}</div>
      {scheduleStatus.text && <div className={`schedule-feedback ${scheduleStatus.kind}`} role={scheduleStatus.kind === 'error' ? 'alert' : 'status'}>{scheduleStatus.text}</div>}
      {scheduleFormOpen && <form className="doctor-schedule-form" onSubmit={saveSchedule}>
        <fieldset className="weekday-picker"><legend>Weekdays {editingSchedule && '(choose one day)'}</legend>{WEEKDAYS.map((day, index) => <label key={day}><input type="checkbox" checked={days.includes(index)} onChange={(event) => setDays((current) => editingSchedule ? (event.target.checked ? [index] : []) : event.target.checked ? [...current, index].sort() : current.filter((value) => value !== index))} /><span>{day}</span></label>)}</fieldset>
        <label>Start time<input type="time" required value={scheduleForm.start_time} onChange={(event) => setScheduleForm({ ...scheduleForm, start_time: event.target.value })} /></label>
        <label>End time<input type="time" required value={scheduleForm.end_time} onChange={(event) => setScheduleForm({ ...scheduleForm, end_time: event.target.value })} /></label>
        <label>Break starts<input type="time" value={scheduleForm.break_start_time} onChange={(event) => setScheduleForm({ ...scheduleForm, break_start_time: event.target.value })} /></label>
        <label>Break ends<input type="time" value={scheduleForm.break_end_time} onChange={(event) => setScheduleForm({ ...scheduleForm, break_end_time: event.target.value })} /></label>
        <label>Appointment duration<select value={scheduleForm.slot_duration_minutes} onChange={(event) => setScheduleForm({ ...scheduleForm, slot_duration_minutes: event.target.value })}>{[5, 10, 15, 20, 30, 45, 60, 90, 120, 180].map((minutes) => <option value={minutes} key={minutes}>{minutes} minutes</option>)}</select></label>
        <div className="doctor-schedule-actions"><button className="button button-primary" disabled={busy || !days.length}>{busy ? 'Saving…' : editingSchedule ? 'Save changes' : 'Save selected weekdays'}</button><button className="button button-quiet" type="button" onClick={resetScheduleForm} disabled={busy}>Cancel</button></div>
      </form>}
      <div className="doctor-schedule-table-wrap"><table className="doctor-schedule-table"><thead><tr><th>Weekday</th><th>Consultation hours</th><th>Duration</th><th>Break</th><th>Status</th><th>Actions</th></tr></thead><tbody>{WEEKDAYS.map((day, index) => {
        const daySchedules = schedules.filter((row) => Number(row.day_of_week) === index).sort((a, b) => a.start_time.localeCompare(b.start_time))
        return daySchedules.length ? daySchedules.map((row) => <tr className={row.is_active ? '' : 'inactive'} key={row.id}><th scope="row">{row.day_name || day}</th><td><Clock3 size={14} /> {inputTime(row.start_time)}–{inputTime(row.end_time)}</td><td>{row.slot_duration_minutes || 'Default'} min</td><td>{row.break_start_time ? `${inputTime(row.break_start_time)}–${inputTime(row.break_end_time)}` : '—'}</td><td><span className={`status ${row.is_active ? 'status-active' : 'status-inactive'}`}>{row.is_active ? 'Active' : 'Inactive'}</span></td><td><div className="doctor-schedule-row-actions"><button className="button button-outline" type="button" onClick={() => editSchedule(row)} disabled={busy}><Pencil size={13} /> Edit</button><button className="button button-quiet" type="button" onClick={() => deactivateSchedule(row)} disabled={busy}>{row.is_active ? 'Deactivate' : 'Activate'}</button></div></td></tr>) : <tr key={day}><th scope="row">{day}</th><td colSpan="5" className="schedule-no-hours">No schedule configured</td></tr>
      })}</tbody></table>{scheduleLoading && <p className="doctor-schedule-empty">Loading weekly schedules…</p>}{!scheduleLoading && !schedules.length && <p className="doctor-schedule-empty">No weekly schedules yet. Select Add Schedule to set your consultation hours.</p>}</div>
    </section>

    <section className="panel doctor-schedule-panel">
      <div className="panel-head"><div><span className="eyebrow">DATE OVERRIDES</span><h3>{editingOverride ? 'Edit date override' : 'Add availability change'}</h3></div></div>
      <form className="doctor-override-form" onSubmit={saveOverride}>
        <label>Date<input required type="date" min={localToday()} value={overrideForm.date} onChange={(event) => setOverrideForm({ ...overrideForm, date: event.target.value })} /></label>
        <label>Change<select value={overrideForm.kind} onChange={(event) => setOverrideForm({ ...overrideForm, kind: event.target.value })}><option value="blocked">Block a time period</option><option value="day">Unavailable all day</option><option value="extra">Add consultation hours</option></select></label>
        {overrideForm.kind !== 'day' && <><label>Start time<input type="time" required value={overrideForm.start_time} onChange={(event) => setOverrideForm({ ...overrideForm, start_time: event.target.value })} /></label><label>End time<input type="time" required value={overrideForm.end_time} onChange={(event) => setOverrideForm({ ...overrideForm, end_time: event.target.value })} /></label></>}
        <label className="override-reason">Reason<input maxLength="200" value={overrideForm.reason} onChange={(event) => setOverrideForm({ ...overrideForm, reason: event.target.value })} /></label>
        <div className="doctor-schedule-actions"><button className="button button-primary" disabled={busy}>{busy ? 'Saving…' : editingOverride ? 'Save override' : 'Add override'}</button>{editingOverride && <button className="button button-quiet" type="button" onClick={() => { setEditingOverride(null); setOverrideForm(blankOverride()) }}>Cancel edit</button>}</div>
      </form>
      <div className="doctor-schedule-list">{overrides.map((row) => <article className="doctor-schedule-row" key={row.id}><div className="doctor-schedule-day"><CalendarDays size={16} /><b>{row.date}</b><span>{row.is_available ? 'Extra hours' : row.start_time ? 'Blocked period' : 'Unavailable all day'}</span></div><div className="doctor-schedule-hours">{row.start_time ? `${displayTime(row.start_time)} – ${displayTime(row.end_time)}` : 'Full day'}{row.reason && <small>{row.reason}</small>}</div><div className="doctor-schedule-row-actions"><button className="button button-outline" type="button" onClick={() => editOverride(row)} disabled={busy}><Pencil size={13} /> Edit</button><button className="button button-quiet" type="button" onClick={() => deleteOverride(row.id)} disabled={busy}><Trash2 size={13} /> Remove</button></div></article>)}{!overrides.length && <p className="doctor-schedule-empty">No date overrides have been added.</p>}</div>
    </section>

    <section className="panel doctor-schedule-panel">
      <div className="panel-head"><div><span className="eyebrow">UPCOMING BOOKINGS</span><h3>Consultation schedule</h3></div><span className="count-pill">{upcoming.length} visits</span></div>
      <div className="doctor-schedule-list">{upcoming.map((item) => <article className="doctor-schedule-row" key={item.id}><div className="doctor-schedule-day"><CalendarDays size={16} /><b>{item.appointment_date}</b><span>{displayTime(item.start_time)} – {displayTime(item.end_time)}</span></div><div className="doctor-schedule-hours"><b>{item.patient_name}</b><small>Booking #{item.booking_number} · {item.department_name} · {item.reference_number}</small></div><span className={`status status-${String(item.status).toLowerCase().replace(/_/g, '-')}`}>{item.status.replace(/_/g, ' ')}</span></article>)}{!upcoming.length && <p className="doctor-schedule-empty">No upcoming booked consultations.</p>}</div>
    </section>
  </>
}
