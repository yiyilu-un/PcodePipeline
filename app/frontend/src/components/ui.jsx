import { reasonLabel } from '../format'

export function Stat({ label, value, sub }) {
  return (
    <div className="stat">
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      {sub && <div className="stat-sub">{sub}</div>}
    </div>
  )
}

export function StatusBadge({ status }) {
  return <span className={`badge badge-${status}`}>{status}</span>
}

export function ReasonChips({ codes }) {
  if (!codes) return <span className="muted">–</span>
  return (
    <span className="chips">
      {codes.split(',').map((c) => (
        <span key={c} className={`chip chip-${c}`} title={c}>{reasonLabel(c)}</span>
      ))}
    </span>
  )
}

export function Bar({ value, max }) {
  const w = max ? Math.max(2, (100 * value) / max) : 0
  return (
    <span className="bar"><span className="bar-fill" style={{ width: `${w}%` }} /></span>
  )
}

export function ErrorBox({ error }) {
  return error ? <div className="error">{String(error.message || error)}</div> : null
}
