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
      <div className="crumbs"><Link to="/locations">Locations</Link> / {l.onegms_location_name}</div>
      <h1>{l.onegms_location_name} <span className="muted small">admin{l.admin_level}</span></h1>
      <p className="lead">
        {l.pooled_fund_name} ({l.iso3}) · template {l.location_mapped_code} · OneGMS P-code <code>{l.onegms_pcode}</code>
        {l.longitude && <> · {l.latitude}, {l.longitude}</>}
      </p>

      <div className="grid2">
        <section className="card">
          <h2>OneGMS (as of run {runLabel(l.run_id)})</h2>
          <dl className="kv">
            <dt>OneGMS normalized P-code</dt><dd><code>{cur.onegms_normalized_pcode}</code></dd>
            <dt>OneGMS parent</dt><dd>{l.onegms_parent_pcode || l.onegms_parent_location_name
              ? <>{l.onegms_parent_location_name || '–'} <code>{l.onegms_parent_pcode}</code></>
              : <span className="muted">– (admin1)</span>}</dd>
            <dt>OneGMS normalized parent P-code</dt><dd>{cur.onegms_normalized_parent_pcode ? <code>{cur.onegms_normalized_parent_pcode}</code> : '–'}</dd>
            <dt>Source COD version</dt><dd>{cur.cod_old_version || '–'}</dd>
            <dt>Name in source COD</dt><dd>{cur.cod_old_location_name || '–'}</dd>
            <dt>Lines</dt><dd>{num(cur.line_count)}</dd>
            <dt>Review</dt><dd><ReasonChips codes={cur.review_reasons} /></dd>
          </dl>
          {cur.review_text && <p className="review-text">{cur.review_text}</p>}
        </section>
        <section className="card">
          <h2>Latest COD {cur.cod_new_version}</h2>
          <dl className="kv">
            <dt>COD change</dt><dd>{cur.relationship_class || '–'} {cur.match_method && <span className="muted">({cur.match_method})</span>}</dd>
            <dt>Final suggested P-code (COD)</dt><dd>{cur.cod_new_pcode ? <code>{cur.cod_new_pcode}</code> : '–'}</dd>
            <dt>Final suggested name (COD)</dt><dd>{cur.cod_new_location_name || '–'}</dd>
            {cur.cod_split_method && <><dt>Split placed by</dt><dd>{cur.cod_split_method}</dd></>}
          </dl>
          {cur.candidates.length > 0 && (
            <table className="mini wide">
              <thead><tr><th>COD candidate P-code</th><th>COD name</th><th>COD change</th><th className="num">old in new</th><th className="num">new in old</th><th className="num">Similarity</th></tr></thead>
              <tbody>
                {cur.candidates.map((c, i) => (
                  <tr key={i} className={c.cod_new_pcode === cur.cod_new_pcode ? 'hl' : ''}>
                    <td><code>{c.cod_new_pcode || '–'}</code></td><td>{c.cod_new_location_name}</td><td>{c.relationship_class}</td>
                    <td className="num">{f3(c.a_in_b)}</td><td className="num">{f3(c.b_in_a)}</td><td className="num">{f3(c.similarity)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      </div>

      <section className="card">
        <h2>History <span className="muted small">(one row per change)</span></h2>
        <table className="mini wide">
          <thead>
            <tr><th>Since run</th><th>COD source → latest</th><th>COD change</th><th>Final suggested P-code (COD)</th><th>Review</th><th className="num">Lines</th><th>What changed</th></tr>
          </thead>
          <tbody>
            {history.map((h) => (
              <tr key={h.valid_from_run_id}>
                <td><Link to={`/runs/${h.valid_from_run_id}`}>{runLabel(h.valid_from_run_id)}</Link>{h === cur && h.valid_to_run_id && <span className="muted small"> (gone since {runLabel(h.valid_to_run_id)})</span>}</td>
                <td>{h.cod_old_version} → {h.cod_new_version}</td>
                <td>{h.relationship_class}</td>
                <td><code>{h.cod_new_pcode}</code></td>
                <td><ReasonChips codes={h.review_reasons} /></td>
                <td className="num">{num(h.line_count)}</td>
                <td className="small">
                  {Object.entries(h.changed_fields).filter(([f]) => f !== 'budget_amount').map(([f, [o, n]]) => (
                    <div key={f}>{fieldLabel(f)}: <s>{fmtValue(f, o)}</s> → <b>{fmtValue(f, n)}</b></div>
                  ))}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="card">
        <h2>HPC severity at this location <span className="muted small">(current HPC data whose P-code equals the Final suggested P-code (COD) of run {runLabel(data.hpc.run_id)}, when the COD change is {data.hpc.classes.join(', ')})</span></h2>
        {data.hpc.rows.length === 0 ? (
          <p className="muted">{!data.hpc.code ? 'No Final suggested P-code (COD) with one of these COD changes.' : <>No HPC rows for <code>{data.hpc.code}</code>.</>}</p>
        ) : (
          <table className="mini wide">
            <thead>
              <tr><th>Year</th><th>Cluster</th><th>HPC P-code / Final suggested name (COD)</th><th>HPC location</th><th className="num">Adm</th><th className="num">Severity</th><th className="num">IC severity</th><th className="num">People in need</th><th className="num">Targeted</th><th className="num">Reached</th></tr>
            </thead>
            <tbody>
              {data.hpc.rows.map((h) => (
                <tr key={`${h.plan_year}|${h.hpc_pcode}|${h.cluster}`}>
                  <td>{h.plan_year}</td><td>{h.cluster}</td>
                  <td><code>{h.hpc_pcode}</code> <span className="muted small">{h.cod_new_location_name}</span></td>
                  <td className="small">{h.hpc_location_name}</td><td className="num">{h.adm_level}</td>
                  <td className="num">{h.severity ?? ''}</td><td className="num">{h.ic_severity ?? ''}</td>
                  <td className="num">{num(h.people_in_need)}</td><td className="num">{num(h.people_targeted)}</td><td className="num">{num(h.people_reached)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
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
