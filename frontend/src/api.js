const BASE = '/api'

function getToken() {
  return localStorage.getItem('token')
}

function authHeaders() {
  const token = getToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
}

async function request(method, path, body, isFormData = false) {
  const headers = { ...authHeaders() }
  if (!isFormData) {
    headers['Content-Type'] = 'application/json'
  }

  const res = await fetch(`${BASE}${path}`, {
    method,
    headers,
    body: isFormData ? body : (body ? JSON.stringify(body) : undefined),
  })

  if (!res.ok) {
    let detail = `HTTP ${res.status}`
    try {
      const err = await res.json()
      detail = err.detail || detail
    } catch {}
    throw new Error(detail)
  }

  const ct = res.headers.get('content-type') || ''
  if (ct.includes('json')) return res.json()
  return res
}

// Auth
export const auth = {
  register: (email, password) => request('POST', '/auth/register', { email, password }),
  login: (email, password) => request('POST', '/auth/login', { email, password }),
  me: () => request('GET', '/auth/me'),
}

// IMAP accounts
export const imap = {
  list: () => request('GET', '/imap-accounts'),
  create: (data) => request('POST', '/imap-accounts', data),
  update: (id, data) => request('PUT', `/imap-accounts/${id}`, data),
  delete: (id) => request('DELETE', `/imap-accounts/${id}`),
  test: (id) => request('POST', `/imap-accounts/${id}/test`),
}

// Runs
export const runs = {
  list: () => request('GET', '/runs'),
  get: (id) => request('GET', `/runs/${id}`),
  start: (formData) => request('POST', '/runs', formData, true),
  downloadReport: (id) => `${BASE}/runs/${id}/download/report`,
  downloadPdfs: (id) => `${BASE}/runs/${id}/download/pdfs`,
}

export function setToken(token) {
  localStorage.setItem('token', token)
}

export function clearToken() {
  localStorage.removeItem('token')
}
