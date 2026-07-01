import { useState, useEffect } from 'react'
import { Link } from 'react-router-dom'
import { Plus, ChevronRight, FileSearch, Mail, TrendingUp, AlertCircle } from 'lucide-react'
import Layout from '../components/Layout'
import StatusBadge from '../components/StatusBadge'
import { runs as runsApi, imap } from '../api'

function StatCard({ label, value, icon: Icon, color }) {
  return (
    <div className="card p-5 flex items-center gap-4">
      <div className={`w-11 h-11 rounded-xl flex items-center justify-center ${color}`}>
        <Icon className="w-5 h-5 text-white" />
      </div>
      <div>
        <p className="text-2xl font-bold text-gray-900">{value}</p>
        <p className="text-sm text-gray-500">{label}</p>
      </div>
    </div>
  )
}

function formatDate(iso) {
  if (!iso) return '—'
  return new Date(iso).toLocaleString('de-DE', {
    day: '2-digit', month: '2-digit', year: 'numeric',
    hour: '2-digit', minute: '2-digit',
  })
}

export default function Dashboard() {
  const [runList, setRunList] = useState([])
  const [accountCount, setAccountCount] = useState(0)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    Promise.all([runsApi.list(), imap.list()])
      .then(([r, a]) => {
        setRunList(r)
        setAccountCount(a.length)
      })
      .finally(() => setLoading(false))
  }, [])

  const totalFound = runList.reduce((s, r) => s + r.found_count, 0)
  const totalMissing = runList.reduce((s, r) => s + r.missing_count, 0)

  return (
    <Layout>
      {/* Header */}
      <div className="flex items-center justify-between mb-8">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">Dashboard</h1>
          <p className="text-gray-500 text-sm mt-1">Übersicht deiner InvoZipper-Läufe</p>
        </div>
        {accountCount === 0 ? (
          <Link to="/email-accounts" className="btn-secondary">
            <Mail className="w-4 h-4" />
            E-Mail-Konto hinzufügen
          </Link>
        ) : (
          <Link to="/runs/new" className="btn-primary">
            <Plus className="w-4 h-4" />
            Neuer Lauf
          </Link>
        )}
      </div>

      {/* No accounts warning */}
      {!loading && accountCount === 0 && (
        <div className="mb-6 p-4 bg-amber-50 border border-amber-200 rounded-xl flex items-start gap-3">
          <AlertCircle className="w-5 h-5 text-amber-500 shrink-0 mt-0.5" />
          <div>
            <p className="font-medium text-amber-800">Noch kein E-Mail-Konto verbunden</p>
            <p className="text-sm text-amber-700 mt-0.5">
              Füge zuerst ein IMAP-Konto hinzu, damit InvoZipper deine Rechnungen finden kann.{' '}
              <Link to="/email-accounts" className="underline font-medium">Jetzt einrichten →</Link>
            </p>
          </div>
        </div>
      )}

      {/* Stats */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mb-8">
        <StatCard label="Läufe gesamt" value={runList.length} icon={FileSearch} color="bg-navy-800" />
        <StatCard label="Belege gefunden" value={totalFound} icon={TrendingUp} color="bg-green-600" />
        <StatCard label="Belege fehlen" value={totalMissing} icon={AlertCircle} color="bg-red-500" />
      </div>

      {/* Runs list */}
      <div className="card overflow-hidden">
        <div className="px-6 py-4 border-b border-gray-100 flex items-center justify-between">
          <h2 className="font-semibold text-gray-900">Läufe</h2>
          {runList.length > 0 && accountCount > 0 && (
            <Link to="/runs/new" className="btn-primary text-xs py-1.5 px-3">
              <Plus className="w-3.5 h-3.5" />
              Neuer Lauf
            </Link>
          )}
        </div>

        {loading ? (
          <div className="px-6 py-12 text-center text-gray-400">Lädt…</div>
        ) : runList.length === 0 ? (
          <div className="px-6 py-12 text-center">
            <FileSearch className="w-10 h-10 text-gray-300 mx-auto mb-3" />
            <p className="text-gray-500">Noch keine Läufe. Starte jetzt deinen ersten Lauf.</p>
            {accountCount > 0 && (
              <Link to="/runs/new" className="btn-primary mt-4 inline-flex">
                <Plus className="w-4 h-4" />
                Ersten Lauf starten
              </Link>
            )}
          </div>
        ) : (
          <ul className="divide-y divide-gray-100">
            {runList.map((run) => (
              <li key={run.id}>
                <Link
                  to={`/runs/${run.id}`}
                  className="flex items-center gap-4 px-6 py-4 hover:bg-gray-50 transition-colors group"
                >
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 mb-1">
                      <StatusBadge status={run.status} />
                      <span className="text-sm text-gray-500">{formatDate(run.created_at)}</span>
                    </div>
                    <p className="text-sm text-gray-700 truncate">{run.source_files || 'Keine Dateien'}</p>
                    {run.status === 'done' && (
                      <p className="text-xs text-gray-500 mt-0.5">
                        <span className="text-green-600 font-medium">{run.found_count} gefunden</span>
                        {' · '}
                        <span className="text-red-500">{run.missing_count} fehlen</span>
                        {run.mail_without_pdf_count > 0 && (
                          <> · <span className="text-orange-500">{run.mail_without_pdf_count} Mail ohne PDF</span></>
                        )}
                      </p>
                    )}
                    {run.status === 'running' && (
                      <p className="text-xs text-blue-600 mt-0.5">{run.progress_message}</p>
                    )}
                  </div>
                  <ChevronRight className="w-4 h-4 text-gray-400 group-hover:text-gray-600 shrink-0" />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Layout>
  )
}
