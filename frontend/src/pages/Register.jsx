import { useState, useMemo } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { FileText, Loader2, CheckCircle2, XCircle, Eye, EyeOff, Mail, ShieldCheck } from 'lucide-react'
import { useAuth } from '../App'

// ── Passwort-Anforderungen (gespiegelt vom Backend) ───────────────────────────
const RULES = [
  { re: /.{12,}/,                              label: 'Mindestens 12 Zeichen' },
  { re: /[A-Z]/,                               label: 'Mindestens ein Großbuchstabe' },
  { re: /[a-z]/,                               label: 'Mindestens ein Kleinbuchstabe' },
  { re: /\d/,                                  label: 'Mindestens eine Zahl' },
  { re: /[!@#$%^&*()\-_=+[\]{}|;:',.<>?/`~"\\]/, label: 'Mindestens ein Sonderzeichen (!@#…)' },
]

function passwordStrength(password) {
  const met = RULES.filter(r => r.re.test(password)).length
  if (met <= 1) return { level: 0, label: 'Sehr schwach', color: 'bg-red-500' }
  if (met === 2) return { level: 1, label: 'Schwach',      color: 'bg-orange-400' }
  if (met === 3) return { level: 2, label: 'Mäßig',        color: 'bg-yellow-400' }
  if (met === 4) return { level: 3, label: 'Gut',           color: 'bg-lime-500' }
  return            { level: 4, label: 'Stark',          color: 'bg-green-500' }
}

function PasswordStrengthBar({ password }) {
  const strength = useMemo(() => passwordStrength(password), [password])
  const metCount = RULES.filter(r => r.re.test(password)).length

  if (!password) return null

  return (
    <div className="mt-2 space-y-2">
      {/* Balken */}
      <div className="flex gap-1">
        {[0, 1, 2, 3, 4].map(i => (
          <div
            key={i}
            className={`h-1.5 flex-1 rounded-full transition-all duration-300 ${
              i <= strength.level && password ? strength.color : 'bg-gray-200'
            }`}
          />
        ))}
      </div>
      <p className={`text-xs font-medium ${
        strength.level <= 1 ? 'text-red-500' :
        strength.level === 2 ? 'text-yellow-600' : 'text-green-600'
      }`}>
        Passwortstärke: {strength.label}
      </p>

      {/* Anforderungsliste */}
      <ul className="space-y-1 pt-1">
        {RULES.map(({ re, label }) => {
          const ok = re.test(password)
          return (
            <li key={label} className={`flex items-center gap-1.5 text-xs transition-colors ${ok ? 'text-green-600' : 'text-gray-400'}`}>
              {ok
                ? <CheckCircle2 className="w-3.5 h-3.5 shrink-0 text-green-500" />
                : <XCircle     className="w-3.5 h-3.5 shrink-0 text-gray-300" />}
              {label}
            </li>
          )
        })}
      </ul>
    </div>
  )
}

// ── Hauptkomponente ───────────────────────────────────────────────────────────
export default function Register() {
  const { login } = useAuth()
  const navigate   = useNavigate()

  const [step, setStep]         = useState(1)   // 1 = E-Mail+PW, 2 = Code
  const [email, setEmail]       = useState('')
  const [password, setPassword] = useState('')
  const [showPw, setShowPw]     = useState(false)
  const [code, setCode]         = useState('')
  const [error, setError]       = useState('')
  const [loading, setLoading]   = useState(false)
  const [resending, setResending] = useState(false)

  const allRulesMet = RULES.every(r => r.re.test(password))

  // ── Schritt 1: Code anfordern ──────────────────────────────────────────────
  async function handleRequestCode(e) {
    e.preventDefault()
    setError('')
    if (!allRulesMet) {
      setError('Bitte alle Passwort-Anforderungen erfüllen.')
      return
    }
    setLoading(true)
    try {
      const res = await fetch('/api/auth/request-verification', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, password }),
      })
      const data = await res.json()
      if (!res.ok) {
        if (data.detail?.type === 'password_weak') {
          setError(data.detail.errors.join(' · '))
        } else {
          setError(typeof data.detail === 'string' ? data.detail : 'Fehler beim Senden des Codes.')
        }
        return
      }
      setStep(2)
    } catch {
      setError('Netzwerkfehler. Bitte erneut versuchen.')
    } finally {
      setLoading(false)
    }
  }

  // ── Code erneut senden ─────────────────────────────────────────────────────
  async function handleResend() {
    setResending(true)
    setError('')
    try {
      await fetch('/api/auth/request-verification', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, password }),
      })
    } finally {
      setResending(false)
    }
  }

  // ── Schritt 2: Code bestätigen & Konto anlegen ─────────────────────────────
  async function handleVerify(e) {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      const res = await fetch('/api/auth/register', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, code }),
      })
      const data = await res.json()
      if (!res.ok) {
        setError(typeof data.detail === 'string' ? data.detail : 'Ungültiger Code.')
        return
      }
      login(data.access_token, data.user)
      navigate('/dashboard')
    } catch {
      setError('Netzwerkfehler. Bitte erneut versuchen.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen bg-navy-900 flex items-center justify-center p-4">
      <div className="w-full max-w-sm">

        {/* Logo */}
        <div className="text-center mb-8">
          <div className="inline-flex items-center justify-center w-14 h-14 bg-white rounded-2xl shadow-lg mb-4">
            <FileText className="w-8 h-8 text-navy-900" />
          </div>
          <h1 className="text-2xl font-bold text-white">InvoZipper</h1>
          <p className="text-white/60 text-sm mt-1">Konto erstellen</p>
        </div>

        <div className="bg-white rounded-2xl shadow-xl p-8">

          {/* Step-Indicator */}
          <div className="flex items-center gap-2 mb-6">
            {[1, 2].map(s => (
              <div key={s} className={`flex items-center gap-2 ${s < 2 ? 'flex-1' : ''}`}>
                <div className={`w-7 h-7 rounded-full flex items-center justify-center text-xs font-bold transition-colors ${
                  step >= s ? 'bg-navy-800 text-white' : 'bg-gray-200 text-gray-400'
                }`}>{s}</div>
                {s === 1 && <div className={`flex-1 h-0.5 ${step >= 2 ? 'bg-navy-800' : 'bg-gray-200'}`} />}
              </div>
            ))}
          </div>

          {error && (
            <div className="mb-4 p-3 bg-red-50 border border-red-200 text-red-700 text-sm rounded-lg flex items-start gap-2">
              <XCircle className="w-4 h-4 shrink-0 mt-0.5" />
              {error}
            </div>
          )}

          {/* ── Schritt 1 ─────────────────────────────────────────────────── */}
          {step === 1 && (
            <form onSubmit={handleRequestCode} className="space-y-4">
              <h2 className="text-lg font-semibold text-gray-900">Zugangsdaten</h2>

              <div>
                <label className="label">E-Mail-Adresse</label>
                <input
                  type="email"
                  className="input"
                  placeholder="name@beispiel.de"
                  value={email}
                  onChange={e => setEmail(e.target.value)}
                  required
                  autoComplete="email"
                />
              </div>

              <div>
                <label className="label">Passwort</label>
                <div className="relative">
                  <input
                    type={showPw ? 'text' : 'password'}
                    className="input pr-10"
                    placeholder="Sicheres Passwort wählen"
                    value={password}
                    onChange={e => setPassword(e.target.value)}
                    required
                    autoComplete="new-password"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPw(v => !v)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600"
                    tabIndex={-1}
                  >
                    {showPw ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                  </button>
                </div>
                <PasswordStrengthBar password={password} />
              </div>

              <button
                type="submit"
                disabled={loading || !allRulesMet || !email}
                className="btn-primary w-full justify-center py-2.5 mt-2"
              >
                {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Mail className="w-4 h-4" />}
                Bestätigungscode senden
              </button>

              <p className="text-center text-sm text-gray-500">
                Bereits ein Konto?{' '}
                <Link to="/login" className="text-navy-800 font-medium hover:underline">Anmelden</Link>
              </p>
            </form>
          )}

          {/* ── Schritt 2 ─────────────────────────────────────────────────── */}
          {step === 2 && (
            <form onSubmit={handleVerify} className="space-y-5">
              <div>
                <div className="flex items-center justify-center w-12 h-12 bg-blue-50 rounded-xl mx-auto mb-3">
                  <ShieldCheck className="w-6 h-6 text-navy-800" />
                </div>
                <h2 className="text-lg font-semibold text-gray-900 text-center">E-Mail bestätigen</h2>
                <p className="text-sm text-gray-500 text-center mt-1">
                  Wir haben einen 6-stelligen Code an<br />
                  <span className="font-medium text-gray-700">{email}</span> gesendet.
                </p>
              </div>

              <div>
                <label className="label text-center block">Bestätigungscode</label>
                <input
                  type="text"
                  inputMode="numeric"
                  pattern="\d{6}"
                  maxLength={6}
                  className="input text-center text-2xl font-mono tracking-widest py-3"
                  placeholder="000000"
                  value={code}
                  onChange={e => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
                  required
                  autoFocus
                />
                <p className="text-xs text-gray-400 text-center mt-1">Gültig für 10 Minuten</p>
              </div>

              <button
                type="submit"
                disabled={loading || code.length !== 6}
                className="btn-primary w-full justify-center py-2.5"
              >
                {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <ShieldCheck className="w-4 h-4" />}
                Konto erstellen
              </button>

              <div className="text-center space-y-2">
                <button
                  type="button"
                  onClick={handleResend}
                  disabled={resending}
                  className="text-sm text-navy-800 hover:underline disabled:opacity-50"
                >
                  {resending ? 'Wird gesendet…' : 'Code erneut senden'}
                </button>
                <br />
                <button
                  type="button"
                  onClick={() => { setStep(1); setCode(''); setError('') }}
                  className="text-sm text-gray-400 hover:text-gray-600"
                >
                  ← E-Mail oder Passwort ändern
                </button>
              </div>
            </form>
          )}
        </div>
      </div>
    </div>
  )
}
