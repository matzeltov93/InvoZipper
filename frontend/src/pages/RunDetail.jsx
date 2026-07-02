import { useState, useEffect, useRef } from 'react'
import { useParams, useNavigate } from 'react-router-dom'
import {
  Download, ArrowLeft, CheckCircle2, XCircle, AlertTriangle,
  FileText, Folder, RotateCcw, Clock, Loader2, ExternalLink
} from 'lucide-react'
import Layout from '../components/Layout'
import ProgressBar from '../components/ProgressBar'
import StatusBadge from '../components/StatusBadge'
import { runs as runsApi } from '../api'

function DownloadButton({ url, filename, icon, iconBg, label, description }) {
  const [loading, setLoading] = useState(false)

  async function handleClick() {
    setLoading(true)
    try {
      const token = localStorage.getItem('token')
      const res = await fetch(url, { headers: { Authorization: `Bearer ${token}` } })
      if (!res.ok) throw new Error('Download fehlgeschlagen')
      const blob = await res.blob()
      const a = document.createElement('a')
      a.href = URL.createObjectURL(blob)
      a.download = filename
      a.click()
      URL.revokeObjectURL(a.href)
    } catch (e) {
      alert(e.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <button
      onClick={handleClick}
      disabled={loading}
      className="w-full flex items-center gap-3 p-4 border border-gray-200 rounded-xl hover:border-navy-500 hover:bg-navy-50 transition-colors group text-left disabled:opacity-60"
    >
      <div className={`w-10 h-10 rounded-lg flex items-center justify-center shrink-0 ${iconBg}`}>
        {icon}
      </div>
      <div className="flex-1">
        <p className="text-sm font-medium text-gray-900 group-hover:text-navy-800">{label}</p>
        <p className="text-xs text-gray-500">{description}</p>
      </div>
      {loading
        ? <Loader2 className="w-4 h-4 text-gray-400 animate-spin" />
        : <Download className="w-4 h-4 text-gray-400 group-hover:text-navy-800" />}
    </button>
  )
}

function StatCard({ label, value, color }) {
  return (
    <div className={`rounded-xl px-4 py-3 ${color}`}>
      <p className="text-2xl font-bold">{value}</p>
      <p className="text-sm opacity-80">{label}</p>
    </div>
  )
}

function formatDate(iso) {
  if (!iso) return '—'
  return new Date(iso).toLocaleString('de-DE', {
    day: '2-digit', month: 'long', year: 'numeric',
    hour: '2-digit', minute: '2-digit',
  })
}

function formatDuration(start, end) {
  if (!start || !end) return null
  const ms = new Date(end) - new Date(start)
  const mins = Math.floor(ms / 60000)
  const secs = Math.round((ms % 60000) / 1000)
  if (mins > 0) return `${mins} Min. ${secs} Sek.`
  return `${secs} Sek.`
}

export default function RunDetail() {
  const { id } = useParams()
  const navigate = useNavigate()
  const [run, setRun] = useState(null)
  const [loading, setLoading] = useState(true)
  const eventSourceRef = useRef(null)

  // Initial load
  useEffect(() => {
    runsApi.get(id)
      .then((r) => {
        setRun(r)
        setLoading(false)
      })
      .catch(() => { setLoading(false) })
  }, [id])

  // SSE for live progress
  useEffect(() => {
    if (!run) return
    if (run.status === 'done' || run.status === 'error') return

    const token = localStorage.getItem('token')
    const es = new EventSource(`/api/runs/${id}/progress?token=${token}`)
    eventSourceRef.current = es

    es.onmessage = (e) => {
      try {
        const data = JSON.parse(e.data)
        setRun((prev) => ({
          ...prev,
          status: data.status,
          progress_current: data.current,
          progress_total: data.total,
          progress_message: data.message,
          found_count: data.found,
          missing_count: data.missing,
          mail_without_pdf_count: data.mail_no_pdf,
        }))
        if (data.status === 'done' || data.status === 'error') {
          es.close()
          // Reload full run to get download paths
          runsApi.get(id).then(setRun)
        }
      } catch {}
    }

    es.onerror = () => es.close()

    return () => {
      if (eventSourceRef.current) {
        eventSourceRef.current.close()
      }
    }
  }, [run?.status])

  if (loading) {
    return <Layout><div className="text-center py-20 text-gray-400">Lädt…</div></Layout>
  }

  if (!run) {
    return (
      <Layout>
        <div className="text-center py-20">
          <p className="text-gray-500">Lauf nicht gefunden.</p>
          <button onClick={() => navigate('/dashboard')} className="btn-secondary mt-4 inline-flex">
            <ArrowLeft className="w-4 h-4" /> Dashboard
          </button>
        </div>
      </Layout>
    )
  }

  const isRunning = run.status === 'running' || run.status === 'pending'
  const isDone = run.status === 'done'
  const isError = run.status === 'error'
  const duration = formatDuration(run.created_at, run.finished_at)

  return (
    <Layout>
      <div className="max-w-2xl mx-auto">
        {/* Back button */}
        <button onClick={() => navigate('/dashboard')} className="flex items-center gap-1.5 text-sm text-gray-500 hover:text-gray-800 mb-6 transition-colors">
          <ArrowLeft className="w-4 h-4" />
          Zurück zum Dashboard
        </button>

        {/* Header */}
        <div className="card p-6 mb-6">
          <div className="flex items-start justify-between mb-4">
            <div>
              <div className="flex items-center gap-3 mb-2">
                <h1 className="text-xl font-bold text-gray-900">Lauf #{run.id}</h1>
                <StatusBadge status={run.status} />
              </div>
              <p className="text-sm text-gray-500">{run.source_files || 'Keine Dateien angegeben'}</p>
            </div>
          </div>

          <div className="flex items-center gap-4 text-xs text-gray-400">
            <span className="flex items-center gap-1"><Clock className="w-3.5 h-3.5" /> Gestartet: {formatDate(run.created_at)}</span>
            {duration && <span>Dauer: {duration}</span>}
          </div>
        </div>

        {/* Progress (running) */}
        {isRunning && (
          <div className="card p-6 mb-6">
            <h2 className="font-semibold text-gray-900 mb-4">Fortschritt</h2>
            <ProgressBar
              current={run.progress_current}
              total={run.progress_total}
              message={run.progress_message}
              animated
            />
            <p className="mt-4 text-xs text-gray-400">Die Suche läuft im Hintergrund. Du kannst diese Seite im Browser offen lassen.</p>
          </div>
        )}

        {/* Error */}
        {isError && (
          <div className="card p-6 mb-6 border-red-200 bg-red-50">
            <div className="flex items-start gap-3">
              <XCircle className="w-5 h-5 text-red-500 shrink-0 mt-0.5" />
              <div>
                <h2 className="font-semibold text-red-800 mb-1">Fehler aufgetreten</h2>
                <p className="text-sm text-red-700">{run.error_message || 'Unbekannter Fehler.'}</p>
              </div>
            </div>
          </div>
        )}

        {/* Results (done) */}
        {isDone && (
          <>
            {/* Stats */}
            <div className="grid grid-cols-3 gap-3 mb-6">
              <StatCard
                label="Gefunden"
                value={run.found_count}
                color="bg-green-50 text-green-800"
              />
              <StatCard
                label="Mail ohne PDF"
                value={run.mail_without_pdf_count}
                color="bg-orange-50 text-orange-800"
              />
              <StatCard
                label="Fehlt"
                value={run.missing_count}
                color="bg-red-50 text-red-800"
              />
            </div>

            {/* Summary bar */}
            {run.total_count > 0 && (
              <div className="card p-4 mb-6">
                <div className="flex items-center justify-between text-sm mb-2">
                  <span className="text-gray-600 font-medium">{run.total_count} Transaktionen gesamt</span>
                  <span className="text-green-600 font-semibold">
                    {Math.round((run.found_count / run.total_count) * 100)}% gefunden
                  </span>
                </div>
                <div className="h-2.5 bg-gray-200 rounded-full overflow-hidden flex">
                  <div
                    className="h-full bg-green-500 rounded-l-full transition-all"
                    style={{ width: `${(run.found_count / run.total_count) * 100}%` }}
                  />
                  <div
                    className="h-full bg-orange-400 transition-all"
                    style={{ width: `${(run.mail_without_pdf_count / run.total_count) * 100}%` }}
                  />
                </div>
                <div className="flex gap-4 mt-2 text-xs text-gray-500">
                  <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-green-500 inline-block" />Gefunden</span>
                  <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-orange-400 inline-block" />Mail ohne PDF</span>
                  <span className="flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-gray-300 inline-block" />Fehlt</span>
                </div>
              </div>
            )}

            {/* Downloads */}
            <div className="card p-6">
              <h2 className="font-semibold text-gray-900 mb-4">Ergebnisse</h2>
              <div className="space-y-3">
                {/* Status-Report Download */}
                <DownloadButton
                  url={`/api/runs/${id}/download/report`}
                  filename={`status_report_run${id}.xlsx`}
                  icon={<FileText className="w-5 h-5 text-green-700" />}
                  iconBg="bg-green-100"
                  label="Status-Excel herunterladen"
                  description="Übersicht aller Transaktionen für den Steuerberater (.xlsx)"
                />

                {/* Google Drive Link */}
                {run.found_count > 0 && run.drive_folder_url && (
                  <a
                    href={run.drive_folder_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="w-full flex items-center gap-3 p-4 border border-gray-200 rounded-xl hover:border-navy-500 hover:bg-navy-50 transition-colors group text-left"
                  >
                    <div className="w-10 h-10 rounded-lg flex items-center justify-center shrink-0 bg-blue-100">
                      <Folder className="w-5 h-5 text-blue-700" />
                    </div>
                    <div className="flex-1">
                      <p className="text-sm font-medium text-gray-900 group-hover:text-navy-800">PDF-Rechnungen in Google Drive öffnen</p>
                      <p className="text-xs text-gray-500">{run.found_count} Belege im Drive-Ordner</p>
                    </div>
                    <ExternalLink className="w-4 h-4 text-gray-400 group-hover:text-navy-800" />
                  </a>
                )}

                {/* Fallback: ZIP Download (wenn Drive nicht konfiguriert) */}
                {run.found_count > 0 && !run.drive_folder_url && run.pdfs_prefix && (
                  <DownloadButton
                    url={`/api/runs/${id}/download/pdfs`}
                    filename={`belege_run${id}.zip`}
                    icon={<Folder className="w-5 h-5 text-blue-700" />}
                    iconBg="bg-blue-100"
                    label="PDF-Rechnungen herunterladen"
                    description={`${run.found_count} Belege als ZIP-Archiv (.zip)`}
                  />
                )}
              </div>
            </div>
          </>
        )}

        {/* Pending state */}
        {run.status === 'pending' && (
          <div className="card p-6 text-center">
            <RotateCcw className="w-8 h-8 text-gray-400 animate-spin mx-auto mb-3" />
            <p className="text-gray-600">Lauf wird vorbereitet…</p>
          </div>
        )}
      </div>
    </Layout>
  )
}
