import { useState, useMemo } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import {
  FileText, Loader2, Mail, ShieldCheck, KeyRound,
  CheckCircle2, XCircle, Eye, EyeOff, ArrowLeft,
} from 'lucide-react'

// ── Passwort-Anforderungen ────────────────────────────────────────────────────
const RULES = [
  { re: /.{12,}/,                                    label: 'Mindestens 12 Zeichen' },
  { re: /[A-Z]/,                                     label: 'Mindestens ein Großbuchstabe' },
  { re: /[a-z]/,                                     label: 'Mindestens ein Kleinbuchstabe' },
  { re: /\d/,                                        label: 'Mindestens eine Zahl' },
  { re: /[!@#$%^&*()\-_=+[\]{}|;:',.<>?/`~"\\]/,   label: 'Mindestens ein Sonderzeichen (!@#…)' },
]

function passwordStrength(pw) {
  const met = RULES.filter(r => r.re.test(pw)).length
  if (met <= 1) return { level: 0, label: 'Sehr schwach', color: 'bg-red-500' }
  if (met === 2) return { level: 1, label: 'Schwach',      color: 'bg-orange-400' }
  if (met === 3) return { level: 2, label: 'Mäßig',        color: 'bg-yellow-400' }
  if (met === 4) return { level: 3, label: 'Gut',           color: 'bg-lime-500' }
  return            { level: 4, label: 'Stark',          color: 'bg-green-500' }
}

function PasswordStrengthBar({ password }) {
  const strength = useMemo(() => passwordStrength(password), [password])
  if (!password) return null
  return (
    <div className="mt-2 space-y-2">
      <div className="flex gap-1">
        {[0,1,2,3,4].map(i => (
          <div key={i} className={`h-1.5 flex-1 rounded-full transition-all duration-300 ${
            i <= strength.level ? strength.color : 'bg-gray-200'
          }`} />
        ))}
      </div>
      <p className={`text-xs font-medium ${
        strength.level <= 1 ? 'text-red-500' : strength.level === 2 ? 'text-yellow-600' : 'text-green-600'
      }`}>
        Passwortstärke: {strength.label}
      </p>
      <ul className="space-y-1 pt-1">
        {RULES.map(({ re, label }) => {
          const ok = re.test(password)
          return (
            <li key={label} className={`flex items-center gap-1.5 text-xs ${ok ? 'text-green-600' : 'text-gray-400'}`}>
              {ok ? <CheckCircle2 className="w-3.5 h-3.5 shrink-0 text-green-500" />
                  : <XCircle     className="w-3.5 h-3.5 shrink-0 text-gray-300" />}
              {label}
            </li>
          )
        })}
      </ul>
    </div>
  )
}

// ── Step-Indicator ────────────────────────────────────────────────────────────
function StepIndicator({ current, total }) {
  return (
    <div className="flex items-center gap-2 mb-6">
      {Array.from({ length: total }, (_, i) => i + 1).map(s => (
        <div key={s} className={`flex items-center gap-2 ${s < total ? 'flex-1' : ''}`}>
          <div className={`w-7 h-7 rounded-full flex items-center justify-center text-xs font-bold transition-colors ${
            current > s  ? 'bg-green-500 text-white' :
            current === s ? 'bg-navy-800 text-white' : 'bg-gray-200 text-gray-400'
          }`}>
            {current > s ? <CheckCircle2 className="w-4 h-4" /> : s}
          </div>
          {s < total && <div className={`flex-1 h-0.5 transition-colors ${current > s ? 'bg-green-500' : current === s ? 'bg-navy-800' : 'bg-gray-200'}`} />}
        </div>
      ))}
    </div>
  )
}

// ── Hauptkomponente ───────────────────────────────────────────────────────────
export default function ForgotPassword() {
  const navigate = useNavigate()

  const [step, setStep]         = useState(1)
  const [email, setEmail]       = useState('')
  const [code, setCode]         = useState('')
  const [password, setPassword] = useState('')
  const [showPw, setShowPw]     = useState(false)
  const [error, setError]       = useState('')
  const [loading, setLoading]   = useState(false)
  const [resending, setResending] = useState(false)
  const [success, setSuccess]   = useState(false)

  const allRulesMet = RULES.every(r => r.re.test(password))

  // ── Schritt 1: E-Mail einreichen ───────────────────────────────────────────
  async function handleRequestCode(e) {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      const res = await fetch('/api/auth/forgot-password', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email }),
      })
      if (!res.ok) {
        const d = await res.json()
        setError(typeof d.detail === 'string' ? d.detail : 'Fehler beim Senden.')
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
      await fetch('/api/auth/forgot-password', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email }),
      })
    } finally {
      setResending(false)
    }
  }

  // ── Schritt 2 → 3: Code bestätigen (nur prüfen ob Format stimmt, Reset erfolgt im letzten Schritt) ─
  function handleCodeSubmit(e) {
    e.preventDefault()
    setError('')
    if (code.length !== 6) {
      setError('Bitte einen 6-stelligen Code eingeben.')
      return
    }
    setStep(3)
  }

  // ── Schritt 3: Neues Passwort setzen ──────────────────────────────────────
  async function handleReset(e) {
    e.preventDefault()
    setError('')
    if (!allRulesMet) {
      setError('Bitte alle Passwort-Anforderungen erfüllen.')
      return
    }
    setLoading(true)
    try {
      const res = await fetch('/api/auth/reset-password', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, code, new_password: password }),
      })
      const data = await res.json()
      if (!res.ok) {
        if (data.detail?.type === 'password_weak') {
          setError(data.detail.errors.join(' · '))
        } else {
          setError(typeof data.detail === 'string' ? data.detail : 'Fehler beim Zurücksetzen.')
        }
        // Bei falschem Code zurück zu Schritt 2
        if (res.status === 400 && typeof data.detail === 'string' && data.detail.includes('Code')) {
          setStep(2)
          setCode('')
        }
        return
      }
      setSuccess(true)
    } catch {
      setError('Netzwerkfehler. Bitte erneut versuchen.')
    } finally {
      setLoading(false)
    }
  }

  // ── Erfolgsmeldung ─────────────────────────────────────────────────────────
  if (success) {
    return (
      <div className="min-h-screen bg-navy-900 flex items-center justify-center p-4">
        <div className="w-full max-w-sm">
          <div className="bg-white rounded-2xl shadow-xl p-8 text-center">
            <div className="w-16 h-16 bg-green-100 rounded-full flex items-center justify-center mx-auto mb-4">
              <CheckCircle2 className="w-9 h-9 text-green-500" />
            </div>
            <h2 className="text-xl font-semibold text-gray-900 mb-2">Passwort geändert</h2>
            <p className="text-gray-500 text-sm mb-6">
              Dein Passwort wurde erfolgreich zurückgesetzt.<br />
              Du kannst dich jetzt mit deinem neuen Passwort anmelden.
            </p>
            <button onClick={() => navigate('/login')} className="btn-primary w-full justify-center py-2.5">
              Zur Anmeldung
            </button>
          </div>
        </div>
      </div>
    )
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
          <p className="text-white/60 text-sm mt-1">Passwort zurücksetzen</p>
        </div>

        <div className="bg-white rounded-2xl shadow-xl p-8">
          <StepIndicator current={step} total={3} />

          {error && (
            <div className="mb-4 p-3 bg-red-50 border border-red-200 text-red-700 text-sm rounded-lg flex items-start gap-2">
              <XCircle className="w-4 h-4 shrink-0 mt-0.5" />
              {error}
            </div>
          )}

          {/* ── Schritt 1: E-Mail ─────────────────────────────────────────── */}
          {step === 1 && (
            <form onSubmit={handleRequestCode} className="space-y-4">
              <div>
                <h2 className="text-lg font-semibold text-gray-900 mb-1">E-Mail-Adresse</h2>
                <p className="text-sm text-gray-500 mb-4">
                  Gib deine E-Mail-Adresse ein. Wir senden dir einen Code zum Zurücksetzen.
                </p>
                <label className="label">E-Mail-Adresse</label>
                <input
                  type="email"
                  className="input"
                  placeholder="name@beispiel.de"
                  value={email}
                  onChange={e => setEmail(e.target.value)}
                  required
                  autoFocus
                  autoComplete="email"
                />
              </div>
              <button type="submit" disabled={loading || !email} className="btn-primary w-full justify-center py-2.5">
                {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <Mail className="w-4 h-4" />}
                Code senden
              </button>
              <Link to="/login" className="flex items-center justify-center gap-1.5 text-sm text-gray-400 hover:text-gray-700 mt-2">
                <ArrowLeft className="w-3.5 h-3.5" /> Zurück zur Anmeldung
              </Link>
            </form>
          )}

          {/* ── Schritt 2: Code eingeben ───────────────────────────────────── */}
          {step === 2 && (
            <form onSubmit={handleCodeSubmit} className="space-y-5">
              <div className="text-center">
                <div className="w-12 h-12 bg-blue-50 rounded-xl flex items-center justify-center mx-auto mb-3">
                  <ShieldCheck className="w-6 h-6 text-navy-800" />
                </div>
                <h2 className="text-lg font-semibold text-gray-900">Code eingeben</h2>
                <p className="text-sm text-gray-500 mt-1">
                  Wir haben einen Code an<br />
                  <span className="font-medium text-gray-700">{email}</span> gesendet.
                </p>
              </div>
              <div>
                <label className="label text-center block">6-stelliger Code</label>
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
              <button type="submit" disabled={code.length !== 6} className="btn-primary w-full justify-center py-2.5">
                <ShieldCheck className="w-4 h-4" />
                Code bestätigen
              </button>
              <div className="text-center space-y-2">
                <button type="button" onClick={handleResend} disabled={resending}
                  className="text-sm text-navy-800 hover:underline disabled:opacity-50">
                  {resending ? 'Wird gesendet…' : 'Code erneut senden'}
                </button>
                <br />
                <button type="button" onClick={() => { setStep(1); setCode(''); setError('') }}
                  className="text-sm text-gray-400 hover:text-gray-600">
                  <ArrowLeft className="w-3 h-3 inline mr-1" />E-Mail ändern
                </button>
              </div>
            </form>
          )}

          {/* ── Schritt 3: Neues Passwort ──────────────────────────────────── */}
          {step === 3 && (
            <form onSubmit={handleReset} className="space-y-4">
              <div>
                <div className="w-12 h-12 bg-navy-50 rounded-xl flex items-center justify-center mx-auto mb-3">
                  <KeyRound className="w-6 h-6 text-navy-800" />
                </div>
                <h2 className="text-lg font-semibold text-gray-900 text-center mb-1">Neues Passwort</h2>
                <p className="text-sm text-gray-500 text-center mb-4">Wähle ein sicheres neues Passwort.</p>
              </div>
              <div>
                <label className="label">Neues Passwort</label>
                <div className="relative">
                  <input
                    type={showPw ? 'text' : 'password'}
                    className="input pr-10"
                    placeholder="Sicheres Passwort wählen"
                    value={password}
                    onChange={e => setPassword(e.target.value)}
                    required
                    autoFocus
                    autoComplete="new-password"
                  />
                  <button type="button" tabIndex={-1}
                    onClick={() => setShowPw(v => !v)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600">
                    {showPw ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                  </button>
                </div>
                <PasswordStrengthBar password={password} />
              </div>
              <button type="submit" disabled={loading || !allRulesMet}
                className="btn-primary w-full justify-center py-2.5 mt-2">
                {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : <KeyRound className="w-4 h-4" />}
                Passwort zurücksetzen
              </button>
              <button type="button" onClick={() => { setStep(2); setError('') }}
                className="w-full text-center text-sm text-gray-400 hover:text-gray-600">
                <ArrowLeft className="w-3 h-3 inline mr-1" />Code erneut eingeben
              </button>
            </form>
          )}
        </div>
      </div>
    </div>
  )
}
