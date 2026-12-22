import { useEffect, useState } from 'react'
import { CalendarDays, Clock3, Pencil, Plus, Trash2 } from 'lucide-react'
import { results } from './api.js'
import { doctorService } from './services.js'
import { formatTime12Hour } from './formatters.js'

const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
const TIME_OPTIONS = Array.from({ length: 96 }, (_, index) => {
  const hour = String(Math.floor(index / 4)).padStart(2, '0')
  const minute = String((index % 4) * 15).padStart(2, '0')
  const value = `${hour}:${minute}`
  return { value, label: formatTime12Hour(value) }
})
const blank = () => ({ doctor: '', days: [], start_time: '', end_time: '', notes: '', is_active: true })
const hhmm = (value) => value?.slice(0, 5) || ''
const displayTime = (value) => formatTime12Hour(value) || '—'

export default function DoctorRounds({ user, onToast }) {
  const isAdmin = user.primary_role === 'ADMIN'
  const [rows, setRows] = useState([])
  const [doctors, setDoctors] = useState([])
  const [form, setForm] = useState(blank)
  const [editing, setEditing] = useState(null)
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function load() {
    try { setRows(results(isAdmin ? await doctorService.adminRounds() : await doctorService.ownRounds())) }
    catch (err) { setError(err.message || 'Could not load rounds schedules.') }
  }
  useEffect(() => { load(); if (isAdmin) doctorService.list({}).then((data) => setDoctors(results(data))).catch((err) => setError(err.message)) }, [isAdmin])

  function edit(row) {
    setEditing(row.id); setOpen(true); setError('')
    setForm({ doctor: row.doctor, days: [Number(row.day_of_week)], start_time: hhmm(row.start_time), end_time: hhmm(row.end_time), notes: row.notes || '', is_active: row.is_active })
  }

  function toggleDay(dayIndex) {
    setForm((current) => {
      if (editing) return { ...current, days: [dayIndex] }
      const exists = current.days.includes(dayIndex)
      return { ...current, days: exists ? current.days.filter((item) => item !== dayIndex) : [...current.days, dayIndex].sort((a, b) => a - b) }
    })
  }

  async function save(event) {
    event.preventDefault(); setError('')
    if (!form.days.length || !form.start_time || !form.end_time || form.start_time >= form.end_time) {
      setError('Choose at least one day and a start time earlier than the end time.'); return
    }
    setBusy(true)
    const basePayload = { doctor: form.doctor, start_time: form.start_time, end_time: form.end_time, notes: form.notes, is_active: form.is_active }
    try {
      if (editing) {
        const payload = { ...basePayload, day_of_week: form.days[0] }
        if (isAdmin) await doctorService.updateAdminRounds(editing, payload)
        else await doctorService.updateOwnRounds(editing, payload)
      } else {
        let created = 0
        try {
          for (const day_of_week of form.days) {
            const payload = { ...basePayload, day_of_week }
            if (isAdmin) await doctorService.addAdminRounds(payload)
            else await doctorService.addOwnRounds(payload)
            created += 1
          }
        } catch (err) {
          if (created) await load()
          throw new Error(created ? `${created} day(s) saved; remaining failed: ${err.message}` : err.message)
        }
      }
      setEditing(null); setOpen(false); setForm(blank()); await load()
      onToast(editing ? 'Rounds schedule updated.' : 'Rounds schedule saved.')
    } catch (err) { setError(err.message || 'Could not save rounds schedule.') }
    finally { setBusy(false) }
  }

  async function remove(row) {
    setBusy(true)
    try {
      if (isAdmin) await doctorService.deleteAdminRounds(row.id)
      else await doctorService.deleteOwnRounds(row.id)
      await load(); onToast('Rounds schedule removed.')
    } catch (err) { setError(err.message || 'Could not remove rounds schedule.') }
    finally { setBusy(false) }
  }

  return <>
    <div className="page-heading"><div><span className="eyebrow">DOCTOR ROUNDS</span><h1>{isAdmin ? 'Doctor rounds schedules' : 'My rounds schedule'}</h1><p>Manage recurring rounds times separately from appointment availability.</p></div><button className="button button-primary" onClick={() => { setEditing(null); setForm(blank()); setOpen(true); setError('') }}><Plus size={14} /> Add rounds time</button></div>
    {error && <div className="inline-error" role="alert">{error}</div>}
    {open && <section className="panel"><div className="panel-head"><div><span className="eyebrow">SCHEDULE DETAILS</span><h3>{editing ? 'Edit rounds time' : 'Add rounds time'}</h3></div></div>
      <form className="form-grid" onSubmit={save}>
        {isAdmin && <label className="field"><span>Doctor</span><select required value={form.doctor} onChange={(event) => setForm({ ...form, doctor: event.target.value })}><option value="">Select a doctor</option>{doctors.map((doctor) => <option key={doctor.id} value={doctor.id}>{doctor.full_name} · {doctor.department_name}</option>)}</select></label>}
        <div className="field field-wide"><span>{editing ? 'Day' : 'Weekdays (select one or more)'}</span><div className="heading-actions" style={{ flexWrap: 'wrap', gap: 6 }}>{DAYS.map((day, index) => <button type="button" key={day} className={`button ${form.days.includes(index) ? 'button-primary' : 'button-outline'}`} onClick={() => toggleDay(index)}>{day.slice(0, 3)}</button>)}</div></div>
        <label className="field"><span>Start time</span><select required value={form.start_time} onChange={(event) => setForm({ ...form, start_time: event.target.value })}><option value="">Select start time</option>{TIME_OPTIONS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}</select></label>
        <label className="field"><span>End time</span><select required value={form.end_time} onChange={(event) => setForm({ ...form, end_time: event.target.value })}><option value="">Select end time</option>{TIME_OPTIONS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}</select></label>
        <label className="field field-wide"><span>Notes (optional)</span><input maxLength="200" value={form.notes} onChange={(event) => setForm({ ...form, notes: event.target.value })} placeholder="Location or brief rounds note" /></label>
        {editing && <label className="field"><span>Schedule status</span><select value={String(form.is_active)} onChange={(event) => setForm({ ...form, is_active: event.target.value === 'true' })}><option value="true">Active</option><option value="false">Inactive</option></select></label>}
        <div className="form-footer"><button className="button button-primary" disabled={busy || !form.days.length || (isAdmin && !form.doctor)}>{busy ? 'Saving…' : 'Save rounds schedule'}</button><button type="button" className="button button-quiet" onClick={() => { setOpen(false); setEditing(null); setForm(blank()) }}>Cancel</button></div>
      </form>
    </section>}
    <section className="panel"><div className="panel-head"><div><span className="eyebrow">WEEKLY ROUNDS</span><h3>Rounds schedule</h3></div></div>
      <div className="doctor-schedule-list">{rows.map((row) => <article className="doctor-schedule-row" key={row.id}><div className="doctor-schedule-day"><CalendarDays size={16} /><b>{row.day_name || DAYS[row.day_of_week]}</b><span>{row.doctor_name || 'Your rounds'}</span></div><div className="doctor-schedule-hours"><Clock3 size={14} /> {displayTime(row.start_time)} – {displayTime(row.end_time)}{row.notes && <small>{row.notes}</small>}</div><span className={`status ${row.is_active ? 'status-active' : 'status-inactive'}`}>{row.is_active ? 'Active' : 'Inactive'}</span><div className="doctor-schedule-row-actions"><button className="button button-outline" disabled={busy} onClick={() => edit(row)}><Pencil size={13} /> Edit</button><button className="button button-quiet" disabled={busy} onClick={() => remove(row)}><Trash2 size={13} /> Remove</button></div></article>)}{!rows.length && <p className="doctor-schedule-empty">No rounds schedule has been added.</p>}</div>
    </section>
  </>
}
