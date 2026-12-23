import { api } from './api.js'

const query = (params = {}) => {
  const values = Object.fromEntries(Object.entries(params).filter(([, value]) => value !== '' && value != null))
  const search = new URLSearchParams(values).toString()
  return search ? `?${search}` : ''
}

export const authService = {
  login: (payload) => api.post('/auth/login/', payload, { public: true }),
  register: (payload) => api.post('/auth/register/', payload, { public: true }),
  verifyEmail: (payload) => api.post('/auth/verify-email/', payload, { public: true }),
  resendOtp: (payload) => api.post('/auth/resend-otp/', payload, { public: true }),
  requestPasswordReset: (payload) => api.post('/auth/password-reset/request/', payload, { public: true }),
  verifyPasswordResetOtp: (payload) => api.post('/auth/password-reset/verify/', payload, { public: true }),
  confirmPasswordReset: (payload) => api.post('/auth/password-reset/confirm/', payload, { public: true }),
  requestChangePasswordOtp: () => api.post('/auth/change-password/', {}),
  verifyChangePasswordOtp: (otp) => api.post('/auth/change-password/verify/', { otp }),
  confirmChangePassword: (payload) => api.post('/auth/change-password/confirm/', payload),
  refresh: (refresh) => api.post('/auth/token/refresh/', { refresh }, { public: true }),
  logout: (refresh) => api.post('/auth/logout/', { refresh }),
  me: () => api.get('/auth/me/'),
}

export const profileService = {
  current: () => api.get('/auth/me/'),
  update: (payload) => api.patch('/auth/me/', payload),
}

export const userService = {
  list: (params) => api.getAll(`/users/${query(params)}`),
  get: (id) => api.get(`/users/${id}/`),
  create: (payload) => api.post('/users/', payload),
  update: (id, payload) => api.patch(`/users/${id}/`, payload),
  activate: (id) => api.post(`/users/${id}/activate/`),
  deactivate: (id) => api.post(`/users/${id}/deactivate/`),
  remove: (id) => api.delete(`/users/${id}/`),
}

export const healthService = { check: () => api.get('/health/', { public: true }) }

export const chatbotService = {
  publicMessage: (payload) => api.post('/chatbot/public/message/', payload, { public: true }),
  guestSlots: (params) => api.get(`/chatbot/guest/slots/${query(params)}`, { public: true }),
  createGuestProposal: (payload) => api.post('/chatbot/guest/proposal/', payload, { public: true }),
  sendGuestOtp: (payload) => api.post('/chatbot/guest/otp/send/', payload, { public: true }),
  confirmGuestBooking: (payload) => api.post('/chatbot/guest/confirm/', payload, { public: true }),
  requestGuestTrackingOtp: (payload) => api.post('/chatbot/guest/tracking/otp/send/', payload, { public: true }),
  verifyGuestTrackingOtp: (payload) => api.post('/chatbot/guest/tracking/otp/verify/', payload, { public: true }),
  guestTrackingDetails: (payload) => api.post('/chatbot/guest/tracking/details/', payload, { public: true }),
  patientMessage: (payload) => api.post('/chatbot/patient/message/', payload),
  createBookingProposal: (payload) => api.post('/chatbot/patient/proposal/', payload),
  confirmBooking: (payload) => api.post('/chatbot/patient/confirm/', payload),
}

export const departmentService = {
  list: (params) => api.getAll(`/departments/${query(params)}`),
  publicList: (params) => api.getAll(`/departments/public/${query(params)}`, { public: true }),
  create: (payload) => api.post('/departments/', payload),
  update: (id, payload) => api.put(`/departments/${id}/`, payload),
  patch: (id, payload) => api.patch(`/departments/${id}/`, payload),
  deactivate: (id) => api.delete(`/departments/${id}/`),
}

export const doctorService = {
  dashboard: () => api.get('/doctors/me/dashboard/'),
  onboarding: () => api.get('/doctors/me/onboarding/'),
  confirmOnboarding: () => api.post('/doctors/me/onboarding/', {}),
  requestDepartmentCorrection: (payload) => api.post('/doctors/me/department-correction/', payload),
  ownDepartmentCorrections: () => api.get('/doctors/me/department-correction/'),
  departmentCorrectionRequests: () => api.get('/doctors/admin/department-corrections/'),
  reviewDepartmentCorrection: (id, approve) => api.post(`/doctors/admin/department-corrections/${id}/review/`, { approve }),
  list: (params, isPublic = false) => api.getAll(`/doctors/${isPublic ? 'public/' : ''}${query(params)}`, isPublic ? { public: true } : {}),
  get: (id) => api.get(`/doctors/${id}/`),
  create: (payload) => api.post('/doctors/', payload),
  update: (id, payload) => api.put(`/doctors/${id}/`, payload),
  patch: (id, payload) => api.patch(`/doctors/${id}/`, payload),
  deactivate: (id) => api.delete(`/doctors/${id}/`),
  slots: (id, date) => api.get(`/doctors/${id}/slots/${query({ date })}`),
  ownSchedules: () => api.get('/doctors/me/schedules/'),
  ownRounds: () => api.get('/doctors/me/rounds/'),
  addOwnRounds: (payload) => api.post('/doctors/me/rounds/', payload),
  updateOwnRounds: (id, payload) => api.patch(`/doctors/me/rounds/${id}/`, payload),
  deleteOwnRounds: (id) => api.delete(`/doctors/me/rounds/${id}/`),
  adminRounds: (params) => api.getAll(`/doctors/admin/rounds/${query(params)}`),
  addAdminRounds: (payload) => api.post('/doctors/admin/rounds/', payload),
  updateAdminRounds: (id, payload) => api.patch(`/doctors/admin/rounds/${id}/`, payload),
  deleteAdminRounds: (id) => api.delete(`/doctors/admin/rounds/${id}/`),
  addOwnSchedule: (payload) => api.post('/doctors/me/schedules/', payload),
  updateOwnSchedule: (id, payload) => api.patch(`/doctors/me/schedules/${id}/`, payload),
  ownOverrides: () => api.getAll('/doctors/me/overrides/'),
  addOwnOverride: (payload) => api.post('/doctors/me/overrides/', payload),
  updateOwnOverride: (id, payload) => api.patch(`/doctors/me/overrides/${id}/`, payload),
  deleteOwnOverride: (id) => api.delete(`/doctors/me/overrides/${id}/`),
  ownLeaves: () => api.get('/doctors/me/leaves/'),
  applyLeave: (payload) => api.post('/doctors/me/leaves/', payload),
  adminLeaves: () => api.getAll('/doctors/leaves/'),
  reviewLeave: (id, approve) => api.post(`/doctors/leaves/${id}/review/`, { approve }),
}

export const patientService = {
  list: (params) => api.getAll(`/patients/${query(params)}`),
  get: (id) => api.get(`/patients/${id}/`),
  own: () => api.get('/patients/me/'),
  updateOwn: (payload) => api.patch('/patients/me/', payload),
  update: (id, payload) => api.patch(`/patients/${id}/`, payload),
}

export const opPaymentService = {
  current: () => api.get('/patients/op/'),
  createOnlineOrder: () => api.post('/patients/op/payments/online/', {}),
  verifyOnlinePayment: (payload) => api.post('/patients/op/payments/verify/', payload),
  updateReceptionPayment: (appointmentId, payload) => api.post(`/patients/op/appointments/${appointmentId}/payment-status/`, payload),
  receipt: (paymentId) => api.download(`/patients/op/payments/${paymentId}/receipt/`),
  adminReport: (params) => api.get(`/reports/op-payments/${query(params)}`),
}

export const appointmentService = {
  list: (params) => api.getAll(`/appointments/${query(params)}`),
  get: (id) => api.get(`/appointments/${id}/`),
  book: (payload) => api.post('/appointments/book/', payload),
  cancel: (id, payload) => api.post(`/appointments/${id}/cancel/`, payload),
  reschedule: (id, payload) => api.post(`/appointments/${id}/reschedule/`, payload),
  updateStatus: (id, payload) => api.post(`/appointments/${id}/status/`, payload),
  checkIn: (id, payload) => api.post(`/appointments/${id}/check-in/`, payload),
  patientHistory: (id) => api.get(`/appointments/${id}/patient-history/`),
  visitSummary: (id) => api.download(`/appointments/${id}/visit-summary/`),
}

export const prescriptionService = {
  list: (params) => api.getAll(`/prescriptions/${query(params)}`),
  medicineCatalog: () => api.getAll('/prescriptions/medicine-catalog/'),
  get: (id) => api.get(`/prescriptions/${id}/`),
  create: (payload) => api.post('/prescriptions/', payload),
  update: (id, payload) => api.patch(`/prescriptions/${id}/`, payload),
  pdf: (id) => api.download(`/prescriptions/${id}/pdf/`),
}

export const pharmacyService = {
  dashboard: () => api.get('/pharmacy/dashboard/'),
  alerts: () => api.get('/pharmacy/alerts/'),
  medicines: (params) => api.getAll(`/pharmacy/medicines/${query(params)}`),
  categories: () => api.get('/pharmacy/categories/'),
  createMedicine: (payload) => api.post('/pharmacy/medicines/', payload),
  updateMedicine: (id, payload) => api.patch(`/pharmacy/medicines/${id}/`, payload),
  batches: (params) => api.get(`/pharmacy/batches/${query(params)}`),
  purchases: () => api.get('/pharmacy/purchases/'),
  recordPurchase: (payload) => api.post('/pharmacy/purchases/', payload),
  dispenses: () => api.get('/pharmacy/dispenses/'),
  dispense: (payload) => api.post('/pharmacy/dispenses/', payload),
}

export const staffService = {
  list: (params) => api.getAll(`/staff/${query(params)}`),
  tasks: (params) => api.getAll(`/staff/tasks/${query(params)}`),
  updateTask: (id, payload) => api.patch(`/staff/tasks/${id}/`, payload),
  updateTaskStatus: (id, status) => api.post(`/staff/tasks/${id}/status/`, { status }),
  own: () => api.get('/staff/me/'),
  updateOwn: (payload) => api.patch('/staff/me/', payload),
}

export const notificationService = {
  list: () => api.getAll('/notifications/'),
  markRead: (id) => api.post(`/notifications/${id}/read/`),
  markAllRead: () => api.post('/notifications/read-all/'),
}

export const reportService = {
  dashboard: (date) => api.get(`/reports/dashboard/${query({ date })}`),
  daily: (date) => api.get(`/reports/daily/${query({ date })}`),
  exportDaily: (date, format) => api.get(`/reports/daily/export/${query({ date, export_format: format })}`, { responseType: 'blob' }),
  opPayments: (params) => api.get(`/reports/op-payments/${query(params)}`),
}

export const rbacService = {
  catalog: (module) => api.get(`/rbac/catalog/${query({ module })}`),
  roles: () => api.get('/rbac/roles/'),
  createRole: (payload) => api.post('/rbac/roles/', payload),
  updateRole: (id, payload) => api.patch(`/rbac/roles/${id}/`, payload),
}
