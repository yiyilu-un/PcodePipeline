import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import DataTable from '../components/DataTable'
import { ErrorBox, Stat } from '../components/ui'
import { fieldLabel, fmtValue, num, runLabel } from '../format'

const PAGE_SIZE = 50
const CHANGE_LABEL = { added: 'New location', removed: 'Gone', changed: 'Changed' }

/** Compare run b (newer) with run a (older; default: b's previous run). URL: /compare?b=<run>&a=<run> */
export default function ComparePage() {
  const [sp, setSp] = useSearchParams()
  const nav = useNavigate()
  const params = Object.fromEntries(sp.entries())
  const runs = useQuery({ queryKey: ['runs'], queryFn: api.runs })
  const b = params.b || runs.data?.[0]?.id
  const page = Number(params.page || 1)

  const set = (patch, resetPage = true) => {
    const next = { ...params, ...patch, ...(resetPage ? { page: '1' } : {}) }
    Object.keys(next).forEach((k) => (next[k] === '' || next[k] == null) && delete next[k])
    setSp(next)
  }

  const { a: _a, b: _b, page: _p, ...filters } = params
  const diff = useQuery({
    queryKey: ['diff', b, params],
    queryFn: () => api.runDiff(b, { against: params.a, ...filters, page, page_size: PAGE_SIZE }),
    enabled: !!b,
    placeholderData: keepPreviousData,
  })
  const d = diff.data
  const s = d?.summary

  const columns = [
    { key: 'change_type', label: '', render: (r) => <span className={`badge badge-${r.change_type}`}>{CHANGE_LABEL[r.change_type]}</span> },
    { key: 'pooled_fund_name', label: 'Fund' },
    { key: 'location_mapped_code', label: 'Template' },
    { key: 'admin_level', label: 'Adm', align: 'right' },
    { key: 'location_name', label: 'Location', render: (r) => <b>{r.location_name}</b> },
    { key: 'location_pcode', label: 'OneGMS P-code', render: (r) => <code>{r.location_pcode}</code> },
    {
      key: 'fields', label: 'What changed',
      render: (r) => r.change_type !== 'changed'
        ? <span className="muted">suggested {fmtValue('suggested_pcode', (r.fields.suggested_pcode || [])[r.change_type === 'added' ? 1 : 0])}</span>
        : (
          <span className="changes">
            {Object.entries(r.fields).map(([f, [o, n]]) => (
              <span key={f} className="change">
                <span className="change-field">{fieldLabel(f)}</span> <s>{fmtValue(f, o)}</s> → <b>{fmtValue(f, n)}</b>
              </span>
            ))}
          </span>
        ),
    },
  ]

  const runOptions = (runs.data || []).map((r) => (
    <option key={r.id} value={r.id}>{runLabel(r.id)}{r.is_full ? '' : ' (partial)'}</option>
  ))

  return (
    <div className="page">
      <h1>Compare runs</h1>
      <p className="lead">
        What changed per distinct location between two runs. Default: a run against the previous full run.
        Partial runs (<code>--fund</code>, <code>--iso3</code>) are compared only on what they mapped.
      </p>

      <div className="filters">
        <label>Older run
          <select value={params.a || ''} onChange={(e) => set({ a: e.target.value })}>
            <option value="">Previous run{d?.a && !params.a ? ` (${runLabel(d.a.id)})` : ''}</option>
            {runOptions}
          </select>
        </label>
        <label>Newer run
          <select value={b || ''} onChange={(e) => set({ b: e.target.value })}>{runOptions}</select>
        </label>
      </div>
      <ErrorBox error={diff.error} />
      {d && !d.a && <p className="muted">This run has no earlier full run to compare with. Pick an older run above.</p>}

      {s && (
        <>
          <div className="stats">
            <Stat label="Locations changed" value={num(s.changed)} sub={`mapping ${num(s.mapping_changed)} · review ${num(s.review_changed)} · usage ${num(s.usage_changed)}`} />
            <Stat label="New locations" value={num(s.added)} />
            <Stat label="Locations gone" value={num(s.removed)} />
            <Stat label="Review resolved" value={num(s.review_resolved)} sub={`${num(s.review_new)} newly need review`} />
          </div>

          <div className="filters">
            <label>Change
              <select value={params.change_type || ''} onChange={(e) => set({ change_type: e.target.value })}>
                <option value="">All</option>
                <option value="changed">Changed</option>
                <option value="added">New</option>
                <option value="removed">Gone</option>
              </select>
            </label>
            <label>Kind
              <select value={params.category || ''} onChange={(e) => set({ category: e.target.value })}>
                <option value="">Any</option>
                <option value="mapping">Mapping</option>
                <option value="review">Review status</option>
                <option value="usage">Lines / budget</option>
              </select>
            </label>
            <label>Field
              <select value={params.field || ''} onChange={(e) => set({ field: e.target.value })}>
                <option value="">Any</option>
                {Object.entries(s.fields).map(([f, n]) => <option key={f} value={f}>{fieldLabel(f)} ({num(n)})</option>)}
              </select>
            </label>
            <label>Review
              <select value={params.transition || ''} onChange={(e) => set({ transition: e.target.value })}>
                <option value="">Any</option>
                <option value="resolved">Resolved</option>
                <option value="new_review">Newly needs review</option>
              </select>
            </label>
            <label>Fund
              <select value={params.fund || ''} onChange={(e) => set({ fund: e.target.value })}>
                <option value="">All</option>
                {d.funds.map((f) => <option key={f.pooled_fund_id} value={f.pooled_fund_id}>{f.pooled_fund_name} ({(f.changed || 0) + (f.added || 0) + (f.removed || 0)})</option>)}
              </select>
            </label>
            <label className="grow">Search
              <input defaultValue={params.q || ''} placeholder="location name or P-code"
                onKeyDown={(e) => e.key === 'Enter' && set({ q: e.target.value })} />
            </label>
          </div>

          <DataTable
            columns={columns}
            rows={d.items}
            total={d.total}
            page={page}
            pageSize={PAGE_SIZE}
            loading={diff.isFetching}
            onPage={(p) => set({ page: String(p) }, false)}
            onRowClick={(r) => nav(`/locations/${r.id}`)}
          />
          <p className="muted small">
            Comparing <Link to={`/runs/${d.a.id}`}>{runLabel(d.a.id)}</Link> → <Link to={`/runs/${d.b.id}`}>{runLabel(d.b.id)}</Link>
            {d.stored ? ' (stored at ingest)' : ' (computed now)'}.
          </p>
        </>
      )}
    </div>
  )
}
