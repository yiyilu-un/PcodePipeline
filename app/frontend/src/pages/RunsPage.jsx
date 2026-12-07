import { useQuery } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import DataTable from '../components/DataTable'
import { ErrorBox, StatusBadge } from '../components/ui'
import { duration, num, pct, runLabel } from '../format'

export default function RunsPage() {
  const nav = useNavigate()
  const { data = [], isLoading, error } = useQuery({ queryKey: ['runs'], queryFn: api.runs })

  const byId = Object.fromEntries(data.map((r) => [r.id, r]))
  const delta = (r, f) => {
    const p = byId[r.previous_run_id]
    if (!p || p[f] == null || r[f] == null) return null
    const d = r[f] - p[f]
    return d === 0 ? null : <span className={d > 0 ? 'up' : 'down'}> ({d > 0 ? '+' : ''}{num(d)})</span>
  }

  const columns = [
    { key: 'id', label: 'Run', render: (r) => <b>{runLabel(r.id)}</b> },
    { key: 'status', label: 'Status', render: (r) => <StatusBadge status={r.status} /> },
    { key: 'is_full', label: 'Scope', render: (r) => (r.is_full ? 'All funds' : 'Partial') },
    { key: 'dur', label: 'Duration', render: (r) => duration(r.started_at, r.finished_at) },
    { key: 'n_lines', label: 'OneGMS lines', align: 'right', render: (r) => <>{num(r.n_lines)}{delta(r, 'n_lines')}</> },
    { key: 'n_locations', label: 'Distinct locations', align: 'right', render: (r) => <>{num(r.n_locations)}{delta(r, 'n_locations')}</> },
    {
      key: 'n_locations_review', label: 'Need review', align: 'right',
      render: (r) => <>{num(r.n_locations_review)} <span className="muted">{pct(r.n_locations_review, r.n_locations)}</span>{delta(r, 'n_locations_review')}</>,
    },
    { key: 'clean', label: 'Clean lines', align: 'right', render: (r) => pct(r.n_lines - r.n_lines_review, r.n_lines) },
    {
      key: 'diff', label: 'Locations vs previous',
      render: (r) => r.previous_run_id == null ? <span className="muted">–</span> : (
        <Link to={`/compare?b=${r.id}`} onClick={(e) => e.stopPropagation()} className="diffcell">
          <span className="up">~{num(r.diff_changed)}</span> <span className="ok">+{num(r.diff_added)}</span> <span className="bad">−{num(r.diff_removed)}</span>
          {r.diff_review_resolved > 0 && <span className="muted"> · {num(r.diff_review_resolved)} resolved</span>}
        </Link>
      ),
    },
    {
      key: 'lines', label: 'Lines vs previous',
      render: (r) => r.lines_loaded
        ? <span className="small">+{num(r.lines_added)} ~{num(r.lines_changed)} −{num(r.lines_removed)}</span>
        : <span className="muted">–</span>,
    },
    { key: 'git_commit', label: 'Commit', render: (r) => <code>{r.git_commit}</code> },
  ]

  return (
    <div className="page">
      <h1>Pipeline runs</h1>
      <p className="lead">Each ingested run of <code>scripts/run_pipeline.py</code>. Changes are shown against the previous full run.</p>
      <ErrorBox error={error} />
      <DataTable columns={columns} rows={data} total={data.length} loading={isLoading}
        onRowClick={(r) => nav(`/runs/${r.id}`)} />
      {!isLoading && data.length === 0 && (
        <p className="muted">No runs yet. Load one with <code>flask --app app cod ingest-run</code>.</p>
      )}
    </div>
  )
}
