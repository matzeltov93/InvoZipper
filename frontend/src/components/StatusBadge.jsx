const STATUS_CONFIG = {
  pending:  { label: 'Wartend',   className: 'bg-gray-100 text-gray-600' },
  running:  { label: 'Läuft',     className: 'bg-blue-100 text-blue-700' },
  done:     { label: 'Fertig',    className: 'bg-green-100 text-green-700' },
  error:    { label: 'Fehler',    className: 'bg-red-100 text-red-700' },
}

export default function StatusBadge({ status }) {
  const cfg = STATUS_CONFIG[status] || STATUS_CONFIG.pending
  return (
    <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium ${cfg.className}`}>
      {status === 'running' && (
        <span className="w-1.5 h-1.5 rounded-full bg-blue-500 mr-1.5 animate-pulse" />
      )}
      {cfg.label}
    </span>
  )
}
