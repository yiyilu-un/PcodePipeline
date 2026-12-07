import { useQuery } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api/client'
import { ErrorBox, ReasonChips } from '../components/ui'
import { fieldLabel, fmtValue, num, runLabel, usd } from '../format'

const f3 = (v) => (v == null ? '–' : v.toFixed(3))

export default function LocationDetailPage() {
  const { id } = useParams()
  const { data, isLoading, error } = useQuery({ queryKey: ['location', id], queryFn: () => api.location(id) })
  if (isLoading) return <div className="page">Loading…</div>
  if (error) return <div className="page"><ErrorBox error={error} /></div>

  const { location: l, history } = data
  const cur = history[0]

  return (
    <div className="page">
      <div className="crumbs"><Link to="/locations">Locations</Link> / {l.location_name}</div>
      <h1>{l.location_name} <span className="muted small">admin{l.admin_level}</span></h1>
      <p className="lead">
        {l.pooled_fund_name} ({l.iso3}) · template {l.location_mapped_code} · OneGMS P-code <code>{l.location_pcode}</code>
        {l.longitude && <> · {l.latitude}, {l.longitude}</>}
      </p>

      <div className="grid2">
        <section className="card">
          <h2>OneGMS (as used in run {runLabel(cur.run_id)})</h2>
          <dl className="kv">
            <dt>P-code (upgraded)</dt><dd><code>{cur.pcode_upgraded}</code></dd>
            <dt>Source COD version</dt><dd>{cur.source_version || '–'}</dd>
            <dt>Name in source COD</dt><dd>{cur.old_name || '–'}</dd>
            <dt>Lines / budget</dt><dd>{num(cur.line_count)} / {usd(cur.budget_amount)}</dd>
            <dt>Review</dt><dd><ReasonChips codes={cur.review_reasons} /></dd>
          </dl>
          {cur.review_text && <p className="review-text">{cur.review_text}</p>}
        </section>
        <section className="card">
          <h2>Latest COD {cur.latest_version}</h2>
          <dl className="kv">
            <dt>Change</dt><dd>{cur.relationship_class || '–'} {cur.match_method && <span className="muted">({cur.match_method})</span>}</dd>
            <dt>Suggested P-code</dt><dd>{cur.suggested_pcode ? <><code>{cur.suggested_pcode}</code> {cur.suggested_name}</> : '–'}</dd>
            {cur.split_method && <><dt>Split placed by</dt><dd>{cur.split_method}</dd></>}
          </dl>
          {cur.candidates.length > 0 && (
            <table className="mini wide">
              <thead><tr><th>Candidate</th><th>Name</th><th>Change</th><th className="num">old in new</th><th className="num">new in old</th><th className="num">Similarity</th></tr></thead>
              <tbody>
                {cur.candidates.map((c, i) => (
                  <tr key={i} className={c.new_code === cur.suggested_pcode ? 'hl' : ''}>
                    <td><code>{c.new_code || '–'}</code></td><td>{c.new_name}</td><td>{c.relationship_class}</td>
                    <td className="num">{f3(c.a_in_b)}</td><td className="num">{f3(c.b_in_a)}</td><td className="num">{f3(c.similarity)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      </div>

      <section className="card">
        <h2>History across runs</h2>
        <table className="mini wide">
          <thead>
            <tr><th>Run</th><th>Source → latest</th><th>Change</th><th>Suggested</th><th>Review</th><th className="num">Lines</th><th>Changed vs run before</th></tr>
          </thead>
          <tbody>
            {history.map((h) => (
              <tr key={h.run_id}>
                <td><Link to={`/runs/${h.run_id}`}>{runLabel(h.run_id)}</Link></td>
                <td>{h.source_version} → {h.latest_version}</td>
                <td>{h.relationship_class}</td>
                <td><code>{h.suggested_pcode}</code></td>
                <td><ReasonChips codes={h.review_reasons} /></td>
                <td className="num">{num(h.line_count)}</td>
                <td className="small">
                  {Object.entries(h.changed_fields).map(([f, [o, n]]) => (
                    <div key={f}>{fieldLabel(f)}: <s>{fmtValue(f, o)}</s> → <b>{fmtValue(f, n)}</b></div>
                  ))}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="card">
        <h2>OneGMS lines at this location <span className="muted small">(as of run {runLabel(data.lines_as_of)}; lines whose finest level is this location)</span></h2>
        {data.lines.length === 0 ? <p className="muted">No lines.</p> : (
          <table className="mini wide">
            <thead>
              <tr><th>Project</th><th>Organization</th><th>Year</th><th>Allocation</th><th>Cluster</th><th>Status</th><th className="num">%</th><th className="num">Budget</th><th>Since</th></tr>
            </thead>
            <tbody>
              {data.lines.map((ln) => (
                <tr key={ln.line_key}>
                  <td><code>{ln.chf_project_code}</code></td><td>{ln.organization}</td><td>{ln.allocation_year}</td>
                  <td className="small">{ln.allocation_type}</td><td>{ln.cluster_name}</td><td>{ln.project_status}</td>
                  <td className="num">{ln.budget_percent ?? ''}</td><td className="num">{usd(ln.budget_amount)}</td>
                  <td className="small">{runLabel(ln.valid_from_run_id)}{ln.change_type === 'changed' ? ' (changed)' : ''}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  )
}
