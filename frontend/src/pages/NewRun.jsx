import { useState, useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import { Upload, X, Mail, CheckSquare, Square, AlertCircle, Loader2, FileSpreadsheet } from 'lucide-react'
import Layout from '../components/Layout'
import { imap, runs as runsApi } from '../api'

function FileDropZone({ files, onChange }) {
  const inputRef = useRef()
  const [dragging, setDragging] = useState(false)

  function addFiles(newFiles) {
    const allowed = Array.from(newFiles).filter((f) =>
      ['.csv', '.xls', '.xlsx', '.xlsm', '.tsv'].some((ext) => f.name.toLowerCase().endsWith(ext))
    )
    onChange((prev) => {
      const names = new Set(prev.map((f) => f.name))
      return [...prev, ...allowed.filter((f) => !names.has(f.name))]
    })
  }

  return (
    <div>
      <div
        onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => { e.preventDefault(); setDragging(false); addFiles(e.dataTransfer.files) }}
        onClick={() => inputRef.current.click()}
        className={`border-2 border-dashed rounded-xl p-8 text-center cursor-pointer transition-colors ${
          dragging ? 'border-navy-800 bg-navy-50' : 'border-gray-300 hover:border-navy-500 hover:bg-gray-50'
        }`}
      >
        <Upload className="w-8 h-8 text-gray-400 mx-auto mb-2" />
        <p className="text-sm font-medium text-gray-700">Kontoauszug-Dateien hier ablegen</p>
        <p className="text-xs text-gray-400 mt-1">oder klicken zum Auswählen · .csv, .xls, .xlsx</p>
        <input
          ref={inputRef}
          type="file"
          multiple
          accept=".csv,.xls,.xlsx,.xlsm,.tsv"
          className="hidden"
          onChange={(e) => addFiles(e.target.files)}
        />
      </div>

      {files.length > 0 && (
        <ul className="mt-3 space-y-2">
          {files.map((f) => (
            <li key={f.name} className="flex items-center gap-3 p-3 bg-white border border-gray-200 rounded-lg">
              <FileSpreadsheet className="w-4 h-4 text-green-600 shrink-0" />
              <span className="flex-1 text-sm text-gray-700 truncate">{f.name}</span>
              <span className="text-xs text-gray-400 shrink-0">{(f.size / 1024).toFixed(0)} KB</span>
              <button
                onClick={(e) => { e.stopPropagation(); onChange((p) => p.filter((x) => x.name !== f.name)) }}
                className="text-gray-400 hover:text-red-500 transition-colors"
              >
                <X className="w-4 h-4" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

export default function NewRun() {
  const navigate = useNavigate()
  const [accounts, setAccounts] = useState([])
  const [selectedIds, setSelectedIds] = useState([])
  const [files, setFiles] = useState([])
  const [options, setOptions] = useState({ only_missing: true, expenses_only: true, follow_links: true })
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    imap.list().then((list) => {
      setAccounts(list)
      setSelectedIds(list.map((a) => a.id))  // select all by default
    })
  }, [])

  function toggleAccount(id) {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    )
  }

  async function handleSubmit(e) {
    e.preventDefault()
    setError('')
    if (files.length === 0) { setError('Bitte mindestens eine Kontoauszug-Datei hochladen.'); return }
    if (selectedIds.length === 0) { setError('Bitte mindestens ein E-Mail-Konto auswählen.'); return }

    setLoading(true)
    try {
      const fd = new FormData()
      files.forEach((f) => fd.append('files', f))
      fd.append('account_ids', selectedIds.join(','))
      fd.append('only_missing', options.only_missing)
      fd.append('expenses_only', options.expenses_only)
      fd.append('follow_links', options.follow_links)
      const run = await runsApi.start(fd)
      navigate(`/runs/${run.id}`)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <Layout>
      <div className="max-w-2xl mx-auto">
        <div className="mb-8">
          <h1 className="text-2xl font-bold text-gray-900">Neuer Lauf</h1>
          <p className="text-gray-500 text-sm mt-1">Kontoauszüge hochladen und Rechnungssuche starten</p>
        </div>

        {error && (
          <div className="mb-6 p-4 bg-red-50 border border-red-200 text-red-700 text-sm rounded-xl flex items-start gap-2">
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-6">
          {/* Step 1: Files */}
          <div className="card p-6">
            <h2 className="font-semibold text-gray-900 mb-1 flex items-center gap-2">
              <span className="w-6 h-6 rounded-full bg-navy-800 text-white text-xs flex items-center justify-center font-bold">1</span>
              Kontoauszug-Dateien
            </h2>
            <p className="text-sm text-gray-500 mb-4 ml-8">Qonto- oder AmEx-Exporte (.csv, .xlsx)</p>
            <FileDropZone files={files} onChange={setFiles} />
          </div>

          {/* Step 2: Accounts */}
          <div className="card p-6">
            <h2 className="font-semibold text-gray-900 mb-1 flex items-center gap-2">
              <span className="w-6 h-6 rounded-full bg-navy-800 text-white text-xs flex items-center justify-center font-bold">2</span>
              E-Mail-Konten auswählen
            </h2>
            <p className="text-sm text-gray-500 mb-4 ml-8">Welche Postfächer sollen durchsucht werden?</p>

            {accounts.length === 0 ? (
              <div className="flex items-center gap-2 text-sm text-amber-700 bg-amber-50 border border-amber-200 rounded-lg p-3">
                <AlertCircle className="w-4 h-4 shrink-0" />
                Noch keine E-Mail-Konten konfiguriert. Bitte zuerst ein Konto hinzufügen.
              </div>
            ) : (
              <div className="space-y-2">
                {accounts.map((acc) => {
                  const selected = selectedIds.includes(acc.id)
                  return (
                    <button
                      key={acc.id}
                      type="button"
                      onClick={() => toggleAccount(acc.id)}
                      className={`w-full flex items-center gap-3 p-3 rounded-lg border text-left transition-colors ${
                        selected ? 'border-navy-800 bg-navy-50' : 'border-gray-200 hover:bg-gray-50'
                      }`}
                    >
                      {selected
                        ? <CheckSquare className="w-5 h-5 text-navy-800 shrink-0" />
                        : <Square className="w-5 h-5 text-gray-400 shrink-0" />}
                      <div>
                        <p className="text-sm font-medium text-gray-900">{acc.label}</p>
                        <p className="text-xs text-gray-500">{acc.server} · {acc.username}</p>
                      </div>
                    </button>
                  )
                })}
              </div>
            )}
          </div>

          {/* Step 3: Options */}
          <div className="card p-6">
            <h2 className="font-semibold text-gray-900 mb-1 flex items-center gap-2">
              <span className="w-6 h-6 rounded-full bg-navy-800 text-white text-xs flex items-center justify-center font-bold">3</span>
              Optionen
            </h2>
            <div className="mt-4 space-y-3 ml-8">
              {[
                { key: 'only_missing', label: 'Nur fehlende Belege suchen', desc: 'Überspringt Transaktionen, die in Qonto bereits einen Anhang haben' },
                { key: 'expenses_only', label: 'Nur Ausgaben', desc: 'Einnahmen (positive Beträge) werden ignoriert' },
                { key: 'follow_links', label: 'PDF-Links in E-Mails verfolgen', desc: 'Lädt PDFs aus Links nach (z.B. Stripe-Rechnungen)' },
              ].map(({ key, label, desc }) => (
                <label key={key} className="flex items-start gap-3 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={options[key]}
                    onChange={(e) => setOptions((o) => ({ ...o, [key]: e.target.checked }))}
                    className="mt-0.5 w-4 h-4 rounded border-gray-300 text-navy-800"
                  />
                  <div>
                    <p className="text-sm font-medium text-gray-800">{label}</p>
                    <p className="text-xs text-gray-500">{desc}</p>
                  </div>
                </label>
              ))}
            </div>
          </div>

          {/* Submit */}
          <div className="flex gap-3">
            <button type="submit" disabled={loading || accounts.length === 0} className="btn-primary flex-1 justify-center py-3">
              {loading ? <Loader2 className="w-4 h-4 animate-spin" /> : null}
              {loading ? 'Wird gestartet…' : 'Lauf starten'}
            </button>
            <button type="button" onClick={() => navigate('/dashboard')} className="btn-secondary px-6">
              Abbrechen
            </button>
          </div>
        </form>
      </div>
    </Layout>
  )
}
