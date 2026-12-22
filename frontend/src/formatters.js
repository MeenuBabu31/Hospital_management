export const formatTime12Hour = (value) => {
  if (!value) return ''
  const [hours, minutes] = value.slice(0, 5).split(':').map(Number)
  return new Date(2000, 0, 1, hours, minutes).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
}

export const formatDateReadable = (value) => value
  ? new Date(`${value}T12:00:00`).toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' })
  : ''
