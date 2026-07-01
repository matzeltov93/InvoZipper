export default function ProgressBar({ current, total, message, animated = false }) {
  const pct = total > 0 ? Math.round((current / total) * 100) : 0

  return (
    <div className="space-y-2">
      <div className="flex justify-between items-center text-sm">
        <span className="text-gray-600 truncate pr-4">{message || 'Verarbeitung läuft…'}</span>
        <span className="font-semibold text-navy-900 shrink-0">{pct}%</span>
      </div>
      <div className="h-3 bg-gray-200 rounded-full overflow-hidden">
        <div
          className={`h-full bg-navy-800 rounded-full transition-all duration-500 ${animated ? 'progress-animated' : ''}`}
          style={{ width: `${pct}%` }}
        />
      </div>
      {total > 0 && (
        <p className="text-xs text-gray-500">
          {current} von {total} Transaktionen verarbeitet
        </p>
      )}
    </div>
  )
}
