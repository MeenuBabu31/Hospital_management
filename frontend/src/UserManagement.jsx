import { useCallback, useEffect, useState } from 'react'
import { Pencil, Plus, RefreshCw, Trash2, X } from 'lucide-react'
import { results } from './api.js'
import { rbacService, userService } from './services.js'
import PasswordInput from './PasswordInput.jsx'
import { DataTable, ErrorPanel, Field, PageHeading, Status } from './ui.jsx'

const ROLES = [
  { value: 'PATIENT', label: 'Patient' },
  { value: 'DOCTOR', label: 'Doctor' },
  { value: 'STAFF', label: 'Staff' },
  { value: 'ADMIN', label: 'Admin' },
]

const STAFF_SUBTYPES = [
  { value: 'NURSE', label: 'Nurse' },
  { value: 'LAB_TECH', label: 'Laboratory Technician' },
  { value: 'PHARMACIST', label: 'Pharmacist' },
  { value: 'RECEPTIONIST', label: 'Receptionist' },
  { value: 'CLEANING', label: 'Cleaning Staff' },
  { value: 'MAINTENANCE', label: 'Maintenance Staff' },
  { value: 'SECURITY', label: 'Security Staff' },
  { value: 'OTHER', label: 'Other Hospital Worker' },
]

const emptyForm = () => ({
  full_name: '',
  email: '',
  phone: '',
  primary_role: 'PATIENT',
  staff_subtype: 'NONE',
  custom_role: '',
  password: '',
  is_active: true,
})

const roleLabel = (role) => ROLES.find((item) => item.value === role)?.label || role
const subtypeLabel = (subtype) => {
  if (!subtype || subtype === 'NONE') return '—'
  return STAFF_SUBTYPES.find((item) => item.value === subtype)?.label || subtype.replace(/_/g, ' ')
}

export default function UserManagement({ user, onToast, onUser }) {
  const [rows, setRows] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [search, setSearch] = useState('')
  const [roleFilter, setRoleFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [modalOpen, setModalOpen] = useState(false)
  const [editing, setEditing] = useState(null)
  const [form, setForm] = useState(emptyForm)
  const [formError, setFormError] = useState('')
  const [busy, setBusy] = useState(false)
  const [deleteTarget, setDeleteTarget] = useState(null)
  const [deleteBusy, setDeleteBusy] = useState(false)
  const [deleteError, setDeleteError] = useState('')
  const [customRoles, setCustomRoles] = useState([])

  const canManage = (user.permissions || []).includes('user.manage')

  const load = useCallback(() => {
    setLoading(true)
    setError('')
    return userService
      .list({ search: search.trim(), primary_role: roleFilter, is_active: statusFilter })
      .then((data) => setRows(results(data)))
      .catch((err) => {
        setRows([])
        setError(err.message)
      })
      .finally(() => setLoading(false))
  }, [search, roleFilter, statusFilter])

  useEffect(() => {
    const timer = setTimeout(load, search ? 250 : 0)
    return () => clearTimeout(timer)
  }, [load, search])

  useEffect(() => {
    rbacService.roles().then((data) => setCustomRoles((data.results || []).filter((role) => !role.is_system && role.is_active)))
      .catch((err) => setFormError(err.message))
  }, [])

  function openCreate() {
    setEditing(null)
    setForm(emptyForm())
    setFormError('')
    setModalOpen(true)
  }

  function openEdit(row) {
    setEditing(row)
    setForm({
      full_name: row.full_name || '',
      email: row.email || '',
      phone: row.phone || '',
      primary_role: row.primary_role || 'PATIENT',
      staff_subtype: row.primary_role === 'STAFF' ? row.staff_subtype : 'NONE',
      custom_role: row.custom_role || '',
      password: '',
      is_active: row.is_active,
    })
    setFormError('')
    setModalOpen(true)
  }

  function closeModal() {
    if (busy) return
    setModalOpen(false)
    setEditing(null)
    setFormError('')
  }

  function changeRole(value) {
    setForm((current) => ({
      ...current,
      primary_role: value,
      staff_subtype: value === 'STAFF'
        ? (current.staff_subtype && current.staff_subtype !== 'NONE' ? current.staff_subtype : 'OTHER')
        : 'NONE',
      custom_role: value === 'STAFF' ? current.custom_role : '',
    }))
  }

  async function saveUser(event) {
    event.preventDefault()
    setBusy(true)
    setFormError('')
    setSuccess('')
    const payload = {
      full_name: form.full_name.trim(),
      email: form.email.trim(),
      phone: form.phone.trim(),
      primary_role: form.primary_role,
      staff_subtype: form.primary_role === 'STAFF' ? form.staff_subtype : 'NONE',
      custom_role: form.primary_role === 'STAFF' ? form.custom_role || null : null,
    }
    if (form.password) payload.password = form.password
    if (!editing) payload.is_active = form.is_active

    try {
      const saved = editing
        ? await userService.update(editing.id, payload)
        : await userService.create(payload)
      const message = editing ? 'User details updated successfully.' : 'User account created successfully.'
      setSuccess(message)
      onToast(message)
      setModalOpen(false)
      setEditing(null)
      if (editing && editing.id === user.id && onUser) onUser(saved)
      await load()
    } catch (err) {
      setFormError(err.message)
      onToast(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function toggleActive(row) {
    const deactivating = row.is_active
    if (deactivating && !window.confirm(`Deactivate ${row.full_name}? Their active sessions will be invalidated immediately.`)) return
    setError('')
    setSuccess('')
    try {
      const response = deactivating
        ? await userService.deactivate(row.id)
        : await userService.activate(row.id)
      const message = response.message || (deactivating ? 'User account deactivated.' : 'User account activated.')
      setSuccess(message)
      onToast(message)
      await load()
    } catch (err) {
      setError(err.message)
      onToast(err.message)
    }
  }

  async function removeUser() {
    if (!deleteTarget || deleteBusy) return
    setError('')
    setSuccess('')
    setDeleteError('')
    setDeleteBusy(true)
    try {
      await userService.remove(deleteTarget.id)
      const message = 'User account deleted successfully.'
      setSuccess(message)
      onToast(message)
      setDeleteTarget(null)
      await load()
    } catch (err) {
      setDeleteError(err.message)
      onToast(err.message)
    } finally {
      setDeleteBusy(false)
    }
  }

  const headers = [
    'Name',
    'Email',
    'Registration number',
    'Role',
    'Assigned role',
    'Phone',
    'Account status',
    'Actions',
  ]

  const tableRows = rows.map((row) => {
    const isSelf = row.id === user.id
    return [
      <span><b>{row.full_name}</b>{isSelf && <small className="cell-sub">Your account</small>}</span>,
      row.email,
      row.registration_number || '—',
      roleLabel(row.primary_role),
      row.primary_role === 'STAFF' ? row.custom_role_name || 'No custom role' : roleLabel(row.primary_role),
      row.phone || '—',
      <Status value={row.is_active ? 'Active' : 'Inactive'} />,
      <span className="user-actions">
        <button type="button" className="text-button" onClick={() => openEdit(row)} disabled={!canManage}>
          <Pencil size={12} /> Edit
        </button>
        <button
          type="button"
          className={`text-button ${row.is_active ? 'danger-text' : ''}`}
          onClick={() => toggleActive(row)}
          disabled={!canManage || (row.is_active && isSelf)}
          title={row.is_active && isSelf ? 'You cannot deactivate your own account.' : undefined}
        >
          {row.is_active ? 'Deactivate' : 'Activate'}
        </button>
        {!isSelf && (
          <button
            type="button"
            className="text-button danger-text"
            onClick={() => { setDeleteError(''); setDeleteTarget(row) }}
            disabled={!canManage || row.is_superuser}
            title={row.is_superuser ? 'Superuser accounts cannot be deleted through user management.' : undefined}
          >
            <Trash2 size={12} /> Delete
          </button>
        )}
      </span>,
    ]
  })

  return (
    <>
      <PageHeading
        eyebrow="ADMINISTRATION"
        title="User management"
        subtitle="View, create, edit, activate, deactivate, and safely delete registered hospital accounts."
        actions={(
          <button type="button" className="button button-primary" onClick={openCreate} disabled={!canManage}>
            <Plus size={14} /> Add user
          </button>
        )}
      />
      {!canManage && <ErrorPanel message="Your account does not have permission to manage users." />}
      {success && <div className="inline-success user-feedback" role="status">{success}</div>}
      {error && <ErrorPanel message={error} />}
      <div className="filter-row">
        <input
          className="search-input"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Search by name, email or registration number"
          aria-label="Search users"
        />
        <select value={roleFilter} onChange={(event) => setRoleFilter(event.target.value)} aria-label="Filter by role">
          <option value="">All roles</option>
          {ROLES.map((role) => <option key={role.value} value={role.value}>{role.label}</option>)}
        </select>
        <select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)} aria-label="Filter by account status">
          <option value="">All statuses</option>
          <option value="true">Active</option>
          <option value="false">Inactive</option>
        </select>
        <span className="count-pill">{loading ? 'Loading…' : `${rows.length} user${rows.length === 1 ? '' : 's'}`}</span>
        <button type="button" className="button button-outline" onClick={load} disabled={loading}>
          <RefreshCw size={14} /> Refresh
        </button>
      </div>
      <section className="panel">
        <DataTable
          headers={headers}
          rows={tableRows}
          empty={loading ? 'Loading registered users…' : 'No users match these filters.'}
        />
      </section>

      {modalOpen && (
        <div className="modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && closeModal()}>
          <section className="modal-card" role="dialog" aria-modal="true" aria-label={editing ? 'Edit user' : 'Add user'}>
            <div className="modal-head">
              <div>
                <span className="eyebrow">{editing ? 'EDIT ACCOUNT' : 'NEW ACCOUNT'}</span>
                <h3>{editing ? `Edit ${editing.full_name}` : 'Add a new user'}</h3>
              </div>
              <button type="button" className="icon-button" onClick={closeModal} aria-label="Close"><X size={19} /></button>
            </div>
            <form onSubmit={saveUser} className="form-stack">
              <Field label="Full name">
                <input
                  required
                  maxLength="150"
                  value={form.full_name}
                  onChange={(event) => setForm({ ...form, full_name: event.target.value })}
                />
              </Field>
              <Field label="Email">
                <input
                  required
                  type="email"
                  value={form.email}
                  onChange={(event) => setForm({ ...form, email: event.target.value })}
                />
              </Field>
              <Field label="Phone">
                <input
                  maxLength="20"
                  value={form.phone}
                  onChange={(event) => setForm({ ...form, phone: event.target.value })}
                />
              </Field>
              <Field label="Role">
                <select value={form.primary_role} onChange={(event) => changeRole(event.target.value)}>
                  {ROLES.map((role) => <option key={role.value} value={role.value}>{role.label}</option>)}
                </select>
              </Field>
              {form.primary_role === 'STAFF' && <>
                <Field label="Custom role">
                  <select required value={form.custom_role} onChange={(event) => setForm({ ...form, custom_role: event.target.value })}>
                    <option value="">Choose active custom role</option>
                    {customRoles.map((role) => <option key={role.id} value={role.id}>{role.name}</option>)}
                  </select>
                </Field>
                <div className="role-reference"><b>Assigned permissions</b><small>{customRoles.find((role) => role.id === form.custom_role)?.permissions?.join(' · ') || 'Choose a custom role to preview its permissions.'}</small></div>
              </>}
              <Field label={editing ? 'Reset password (leave blank to keep current)' : 'Temporary password'}>
                <PasswordInput
                  label={editing ? 'Reset password' : 'Temporary password'}
                  required={!editing}
                  minLength="8"
                  autoComplete="new-password"
                  value={form.password}
                  onChange={(event) => setForm({ ...form, password: event.target.value })}
                  placeholder={editing ? 'Enter a new password to reset' : 'At least 8 characters'}
                />
              </Field>
              {!editing && (
                <Field label="Account status">
                  <select
                    value={String(form.is_active)}
                    onChange={(event) => setForm({ ...form, is_active: event.target.value === 'true' })}
                  >
                    <option value="true">Active</option>
                    <option value="false">Inactive</option>
                  </select>
                </Field>
              )}
              {formError && <div className="inline-error">{formError}</div>}
              <div className="modal-actions">
                <button type="button" className="button button-quiet" onClick={closeModal} disabled={busy}>Cancel</button>
                <button type="submit" className="button button-primary" disabled={busy || (form.primary_role === 'STAFF' && !form.custom_role)}>
                  {busy ? 'Saving…' : editing ? 'Save changes' : 'Create user'}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}

      {deleteTarget && (
        <div className="modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && !deleteBusy && setDeleteTarget(null)}>
          <section className="modal-card" role="alertdialog" aria-modal="true" aria-labelledby="delete-user-title" aria-describedby="delete-user-description">
            <div className="modal-head">
              <div>
                <span className="eyebrow">PERMANENT ACCOUNT DELETION</span>
                <h3 id="delete-user-title">Delete {deleteTarget.full_name}?</h3>
              </div>
              <button type="button" className="icon-button" onClick={() => setDeleteTarget(null)} disabled={deleteBusy} aria-label="Cancel deletion"><X size={19} /></button>
            </div>
            <p id="delete-user-description" className="muted">This permanently removes login access for {deleteTarget.full_name} ({deleteTarget.email}), role: {roleLabel(deleteTarget.primary_role)}{deleteTarget.primary_role === 'STAFF' ? ` · ${subtypeLabel(deleteTarget.staff_subtype)}` : ''}. The hospital will retain required appointment, medical, pharmacy, operational, and audit history for record-keeping.</p>
            {deleteError && <ErrorPanel message={deleteError} />}
            <div className="modal-actions">
              <button type="button" className="button button-outline" onClick={() => setDeleteTarget(null)} disabled={deleteBusy}>Cancel</button>
              <button type="button" className="button button-outline danger-text" onClick={removeUser} disabled={deleteBusy}>{deleteBusy ? 'Deleting…' : 'Delete account'}</button>
            </div>
          </section>
        </div>
      )}
    </>
  )
}
