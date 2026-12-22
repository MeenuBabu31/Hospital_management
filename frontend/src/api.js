import axios from 'axios'

const API_BASE = (import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000/api/v1').replace(/\/$/, '')
export const tokens = {
  get access() { return localStorage.getItem('medicare.access') },
  get refresh() { return localStorage.getItem('medicare.refresh') },
  save(access, refresh) {
    localStorage.setItem('medicare.access', access)
    if (refresh) localStorage.setItem('medicare.refresh', refresh)
  },
  clear() {
    localStorage.removeItem('medicare.access')
    localStorage.removeItem('medicare.refresh')
  },
}

export const client = axios.create({ baseURL: `${API_BASE}/`, headers: { Accept: 'application/json' } })
let refreshRequest

client.interceptors.request.use((config) => {
  if (!config.public && tokens.access) config.headers.Authorization = `Bearer ${tokens.access}`
  return config
})

client.interceptors.response.use((response) => response, async (error) => {
  const request = error.config
  if (error.response?.status === 401 && request && !request._retried && !request.public && !request.url?.includes('auth/token/refresh/')) {
    request._retried = true
    if (tokens.refresh) {
      try {
        refreshRequest ||= axios.post(`${API_BASE}/auth/token/refresh/`, { refresh: tokens.refresh }, { headers: { Accept: 'application/json' } })
        const { data } = await refreshRequest
        tokens.save(data.access, data.refresh)
        refreshRequest = undefined
        request.headers.Authorization = `Bearer ${data.access}`
        return client(request)
      } catch {
        refreshRequest = undefined
      }
    }
    tokens.clear()
    window.dispatchEvent(new Event('medicare:session-expired'))
  }
  let data = error.response?.data
  if (data instanceof Blob) {
    const text = await data.text()
    try { data = JSON.parse(text) } catch { data = { detail: text } }
  }
  const detail = data?.detail || (data && typeof data === 'object'
    ? Object.entries(data).map(([field, value]) => `${field}: ${Array.isArray(value) ? value.join(', ') : typeof value === 'string' ? value : JSON.stringify(value)}`).join(' · ')
    : '')
  error.message = detail || (error.response ? `Request failed (${error.response.status})` : 'Unable to reach the MediCare API.')
  return Promise.reject(error)
})

const call = async (method, path, body, options = {}) => {
  const config = { ...options, method, url: path.replace(/^\//, '') }
  if (options.public) config.public = true
  if (body !== undefined) config.data = body
  const { data } = await client.request(config)
  return data
}

export const api = {
  get: (path, options = {}) => call('GET', path, undefined, options),
  post: (path, body, options = {}) => call('POST', path, body ?? {}, options),
  patch: (path, body, options = {}) => call('PATCH', path, body ?? {}, options),
  put: (path, body, options = {}) => call('PUT', path, body ?? {}, options),
  delete: (path, options = {}) => call('DELETE', path, undefined, options),
  download: async (path) => {
    const { data } = await client.get(path.replace(/^\//, ''), { responseType: 'blob' })
    return data
  },
  async getAll(path, options = {}) {
    let payload = await call('GET', path, undefined, options)
    if (!Array.isArray(payload?.results)) return payload
    const collected = [...payload.results]
    let next = payload.next
    while (next) {
      const response = await client.get(next, options)
      payload = response.data
      collected.push(...(payload.results || []))
      next = payload.next
    }
    return collected
  },
  base: API_BASE,
}

export function results(payload) {
  return Array.isArray(payload) ? payload : payload?.results || []
}
