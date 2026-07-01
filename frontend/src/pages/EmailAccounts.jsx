import { useState, useEffect } from 'react'
import { Plus, Trash2, CheckCircle2, XCircle, Loader2, Mail, Edit2, ChevronDown, ChevronUp, Info } from 'lucide-react'
import Layout from '../components/Layout'
import { imap } from '../api'

const DEFAULT_FORM = {
  label: '', server: '', port: 993, username: '', password: '', folders: '*', use_ssl: true,
}

function AccountForm({ initial, onSave, onCancel, loading }) {
  const [form, setForm] = useState(initial || DEFAULT_FORM)

  function set(k, v) {
    setForm((f) => ({ ...f, [k]: v }))
  }

  return (
    <form onSubmit={(e) => { e.preventDefault(); onSave(form) }} className="space-y-4">
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <div>
          <label className="label">Bezeichnung *</label>
          <input className="input" placeholder="z.B. info@meinefirma.de" value={form.label}
            onChange={(e) => set('label', e.target.value)} required />
        </div>
        <div>
          <label className="label">IMAP-Server *</label>
          <input className="input" placeholder="imap.gmail.com" value={form.server}
            onChange={(e) => set('server', e.target.value)} required />
        </div>
        <div>
          <label className="label">Benutzername *</label>
          <input className="input" type="text" placeholder="name@beispiel.de oder meinBenutzername" value={form.username}
            onChange={(e) => set('username', e.target.value)} required autoComplete="username" />
          <p className="text-xs text-gray-400 mt-1">Bei manchen Anbietern ist das eine E-Mail-Adresse, bei anderen ein separater Benutzername.</p>
        </div>
        <div>
          <label className="label">{initial ? 'Neues Passwort (leer = unverändert)' : 'App-Passwort *'}</label>
          <input className="input" type="password" placeholder="••••••••" value={form.password}
            onChange={(e) => set('password', e.target.value)} required={!initial} autoComplete="new-password" />
        </div>
        <div>
          <label className="label">Port</label>
          <input className="input" type="number" value={form.port}
            onChange={(e) => set('port', parseInt(e.target.value))} />
        </div>
        <div>
          <label className="label">Ordner (kommagetrennt, * = alle)</label>
          <input className="input" placeholder="* oder INBOX,Sent" value={form.folders}
            onChange={(e) => set('folders', e.target.value)} />
        </div>
      </div>
      <label className="flex items-center gap-2 cursor-pointer">
        <input type="checkbox" checked={form.use_ssl} onChange={(e) => set('use_ssl', e.target.checked)}
          className="w-4 h-4 rounded border-gray-300 text-navy-800" />
        <span className="text-sm text-gray-700">SSL verwenden (empfohlen)</span>
      </label>
      <div className="flex gap-2">
        <button type="submit" disabled={loading} className="btn-primary">
          {loading && <Loader2 className="w-4 h-4 animate-spin" />}
          Speichern
        </button>
        <button type="button" onClick={onCancel} className="btn-secondary">Abbrechen</button>
      </div>
    </form>
  )
}

function AccountRow({ account, onDelete, onUpdate }) {
  const [expanded, setExpanded] = useState(false)
  const [editing, setEditing] = useState(false)
  const [testResult, setTestResult] = useState(null)
  const [testing, setTesting] = useState(false)
  const [saving, setSaving] = useState(false)
  const [deleting, setDeleting] = useState(false)

  async function handleTest() {
    setTesting(true)
    setTestResult(null)
    try {
      const res = await imap.test(account.id)
      setTestResult(res)
    } catch {
      setTestResult({ success: false, message: 'Verbindungstest fehlgeschlagen.' })
    } finally {
      setTesting(false)
    }
  }

  async function handleDelete() {
    if (!confirm(`Konto "${account.label}" wirklich löschen?`)) return
    setDeleting(true)
    try {
      await imap.delete(account.id)
      onDelete(account.id)
    } finally {
      setDeleting(false)
    }
  }

  async function handleUpdate(form) {
    setSaving(true)
    try {
      const updated = await imap.update(account.id, form)
      onUpdate(updated)
      setEditing(false)
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="border border-gray-200 rounded-xl overflow-hidden">
      <div className="flex items-center gap-3 px-4 py-3 bg-white">
        <div className="w-9 h-9 rounded-lg bg-navy-100 flex items-center justify-center shrink-0">
          <Mail className="w-4 h-4 text-navy-800" />
        </div>
        <div className="flex-1 min-w-0">
          <p className="font-medium text-gray-900">{account.label}</p>
          <p className="text-sm text-gray-500">{account.server}:{account.port} · {account.username}</p>
        </div>
        <div className="flex items-center gap-1">
          <button onClick={handleTest} disabled={testing} className="btn-secondary py-1.5 px-2.5 text-xs">
            {testing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : 'Testen'}
          </button>
          <button onClick={() => { setEditing(!editing); setExpanded(true) }}
            className="p-2 text-gray-400 hover:text-gray-700 rounded-lg hover:bg-gray-100">
            <Edit2 className="w-4 h-4" />
          </button>
          <button onClick={handleDelete} disabled={deleting}
            className="p-2 text-gray-400 hover:text-red-500 rounded-lg hover:bg-red-50">
            {deleting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Trash2 className="w-4 h-4" />}
          </button>
          <button onClick={() => setExpanded(!expanded)}
            className="p-2 text-gray-400 hover:text-gray-700 rounded-lg hover:bg-gray-100">
            {expanded ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
          </button>
        </div>
      </div>

      {testResult && (
        <div className={`px-4 py-2 text-sm flex items-center gap-2 ${testResult.success ? 'bg-green-50 text-green-700' : 'bg-red-50 text-red-700'}`}>
          {testResult.success ? <CheckCircle2 className="w-4 h-4 shrink-0" /> : <XCircle className="w-4 h-4 shrink-0" />}
          {testResult.message}
        </div>
      )}

      {expanded && (
        <div className="px-4 py-4 bg-gray-50 border-t border-gray-100">
          {editing ? (
            <AccountForm
              initial={{ ...account, password: '' }}
              onSave={handleUpdate}
              onCancel={() => setEditing(false)}
              loading={saving}
            />
          ) : (
            <div className="text-sm text-gray-600 space-y-1">
              <p><span className="font-medium">Ordner:</span> {account.folders}</p>
              <p><span className="font-medium">SSL:</span> {account.use_ssl ? 'Ja' : 'Nein'}</p>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

export default function EmailAccounts() {
  const [accounts, setAccounts] = useState([])
  const [loading, setLoading] = useState(true)
  const [showForm, setShowForm] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    imap.list().then(setAccounts).finally(() => setLoading(false))
  }, [])

  async function handleCreate(form) {
    setSaving(true)
    setError('')
    try {
      const acc = await imap.create(form)
      setAccounts((a) => [...a, acc])
      setShowForm(false)
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Layout>
      <div className="flex items-center justify-between mb-8">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">E-Mail-Konten</h1>
          <p className="text-gray-500 text-sm mt-1">IMAP-Postfächer für die Rechnungssuche</p>
        </div>
        {!showForm && (
          <button onClick={() => setShowForm(true)} className="btn-primary">
            <Plus className="w-4 h-4" />
            Konto hinzufügen
          </button>
        )}
      </div>

      {/* Hint about App Passwords */}
      <div className="mb-6 p-4 bg-blue-50 border border-blue-200 rounded-xl flex items-start gap-3">
        <Info className="w-5 h-5 text-blue-500 shrink-0 mt-0.5" />
        <p className="text-sm text-blue-700">
          Für Gmail und andere Anbieter mit Zwei-Faktor-Authentifizierung bitte ein <strong>App-Passwort</strong> verwenden. Bei Anbietern ohne App-Passwort-Funktion (z.B. viele Hosting-Anbieter) kann das normale Konto-Passwort verwendet werden.
        </p>
      </div>

      {/* New account form */}
      {showForm && (
        <div className="card p-6 mb-6">
          <h2 className="font-semibold text-gray-900 mb-4">Neues E-Mail-Konto</h2>
          {error && <div className="mb-4 p-3 bg-red-50 border border-red-200 text-red-700 text-sm rounded-lg">{error}</div>}
          <AccountForm
            onSave={handleCreate}
            onCancel={() => { setShowForm(false); setError('') }}
            loading={saving}
          />
        </div>
      )}

      {/* Accounts list */}
      {loading ? (
        <div className="text-center py-12 text-gray-400">Lädt…</div>
      ) : accounts.length === 0 && !showForm ? (
        <div className="card px-6 py-12 text-center">
          <Mail className="w-10 h-10 text-gray-300 mx-auto mb-3" />
          <p className="text-gray-500">Noch keine E-Mail-Konten verbunden.</p>
          <button onClick={() => setShowForm(true)} className="btn-primary mt-4 inline-flex">
            <Plus className="w-4 h-4" />
            Erstes Konto hinzufügen
          </button>
        </div>
      ) : (
        <div className="space-y-3">
          {accounts.map((acc) => (
            <AccountRow
              key={acc.id}
              account={acc}
              onDelete={(id) => setAccounts((a) => a.filter((x) => x.id !== id))}
              onUpdate={(updated) => setAccounts((a) => a.map((x) => x.id === updated.id ? updated : x))}
            />
          ))}
        </div>
      )}
    </Layout>
  )
}
