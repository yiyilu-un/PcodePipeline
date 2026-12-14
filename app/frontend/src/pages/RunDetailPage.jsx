import { useQuery } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api/client'
import { Bar, ErrorBox, Stat, StatusBadge } from '../components/ui'
import { duration, num, pct, reasonLabel, runLabel, usd } from '../format'

export default function RunDetailPage() {
  const { runId } = useParams()
  const { data: r, isLoading, error } = useQuery({ queryKey: ['run', runId], queryFn: () => api.run(runId) })
  if (isLoading) return <div className="page">Loading…</div>
  if (error) return <div className="page"><ErrorBox error={error} /></div>

  const maxReason = Math.max(...r.reasons.map((x) => x.locations), 1)
  const maxRel = Math.max(...r.relationships.map((x) => x.locations), 1)
  const loc = (params) => `/locations?${new URLSearchParams({ run: r.id, ...params })}`

  return (
    <div className="page">
      <div className="crumbs"><Link to="/runs">Runs</Link> / {runLabel(r.id)}</div>
      <h1>Run {runLabel(r.id)} <StatusBadge status={r.status} /></h1>
      <p className="lead">
        Commit <code>{r.git_commit}</code> · Python {r.python_version} · {duration(r.started_at, r.finished_at)}
        {r.previous_run_id && <> · compared with <Link to={`/runs/${r.previous_run_id}`}>{runLabel(r.previous_run_id)}</Link></>}
      </p>

      <div className="stats">
        <Stat label="OneGMS lines" value={num(r.n_lines)} />
        <Stat label="Distinct locations" value={num(r.n_locations)} />
        <Stat label="Locations needing review" value={num(r.n_locations_review)} sub={pct(r.n_locations_review, r.n_locations)} />
        <Stat label="Clean lines" value={pct(r.n_lines - r.n_lines_review, r.n_lines)} sub="target 89%" />
      </div>

      {r.previous_run_id && (
        <section className="card">
          <h2>Changes since {runLabel(r.previous_run_id)}</h2>
          <div className="stats compact">
            <Stat label="Locations changed" value={num(r.diff_changed)} sub={`${num(r.diff_mapping_changed)} in the mapping itself`} />
            <Stat label="New / gone locations" value={`+${num(r.diff_added)} / −${num(r.diff_removed)}`} />
            <Stat label="Review resolved" value={num(r.diff_review_resolved)} sub={`${num(r.diff_review_new)} newly need review`} />
            <Stat label="OneGMS lines" value={r.lines_loaded ? `+${num(r.lines_added)} ~${num(r.lines_changed)} −${num(r.lines_removed)}` : '–'} sub="added / changed / removed" />
          </div>
          {r.cod_updates.length > 0 && (
            <>
              <h3>COD updates seen in this run</h3>
              <table className="mini wide">
                <thead><tr><th>Country</th><th>Version</th><th>Status</th><th>Valid</th><th>What</th></tr></thead>
                <tbody>
                  {r.cod_updates.map((u) => (
                    <tr key={u.iso3 + u.version}>
                      <td><Link to={`/cod/${u.iso3}`}>{u.country_name || u.iso3}</Link></td><td>{u.version}</td>
                      <td>{u.status}</td><td>{u.valid_on} – {u.valid_to || ''}</td><td>{u.change}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </section>
      )}

      <div className="grid2">
        <section className="card">
          <h2>Why locations need review</h2>
          <table className="mini">
            <tbody>
              {r.reasons.map((x) => (
                <tr key={x.code}>
                  <td><Link to={loc({ reason: x.code, needs_review: '1' })}>{reasonLabel(x.code)}</Link></td>
                  <td className="num">{num(x.locations)}</td>
                  <td className="barcell"><Bar value={x.locations} max={maxReason} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
        <section className="card">
          <h2>Relationship to latest COD</h2>
          <table className="mini">
            <tbody>
              {r.relationships.map((x) => (
                <tr key={x.relationship_class}>
                  <td>{x.relationship_class}</td>
                  <td className="num">{num(x.locations)}</td>
                  <td className="barcell"><Bar value={x.locations} max={maxRel} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>

      <section className="card">
        <h2>By pooled fund <span className="muted small">(sorted by budget still to review)</span></h2>
        <table className="mini wide">
          <thead>
            <tr>
              <th>Fund</th><th>ISO3</th><th className="num">Locations</th><th className="num">To review</th>
              <th className="num">Lines to review</th><th className="num">Budget to review</th><th className="num">Share of budget</th>
            </tr>
          </thead>
          <tbody>
            {r.funds.map((f) => (
              <tr key={f.pooled_fund_id}>
                <td><Link to={loc({ fund: f.pooled_fund_id, needs_review: '1' })}>{f.pooled_fund_name}</Link></td>
                <td>{f.iso3}</td>
                <td className="num">{num(f.locations)}</td>
                <td className="num">{num(f.locations_review)}</td>
                <td className="num">{num(f.lines_review)} <span className="muted">/ {num(f.lines)}</span></td>
                <td className="num">{usd(f.budget_review)}</td>
                <td className="num">{pct(f.budget_review, f.budget)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="card">
        <h2>Steps</h2>
        <table className="mini wide">
          <thead><tr><th>#</th><th>Step</th><th>Status</th><th className="num">Rows</th><th className="num">Seconds</th></tr></thead>
          <tbody>
            {r.steps.map((s) => (
              <tr key={s.seq}>
                <td>{s.seq + 1}</td>
                <td>
                  <details>
                    <summary>{s.step}</summary>
                    <pre>{JSON.stringify(s.details, null, 2)}</pre>
                  </details>
                </td>
                <td><StatusBadge status={s.status} /></td>
                <td className="num">{num(s.rows)}</td>
                <td className="num">{s.seconds ?? '–'}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {r.change_table && (
          <p className="small muted">
            Change table: {num(r.change_table.pairs_stored)} version pairs, {num(r.change_table.rows_stored)} rows
            {r.change_table.pairs_computed != null && <> ({num(r.change_table.pairs_computed)} computed in this run, {num(r.change_table.pairs_from_database)} from the database)</>}
            {r.change_table.tau_match != null && <> · τ match {r.change_table.tau_match} · τ same {r.change_table.tau_same} · topo-tools {r.change_table.topo_tools_version}</>}
          </p>
        )}
        <details className="params">
          <summary>Parameters and sources</summary>
          <pre>{JSON.stringify({ parameters: r.params, sources: r.sources }, null, 2)}</pre>
        </details>
      </section>
    </div>
  )
}
