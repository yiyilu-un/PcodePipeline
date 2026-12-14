import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api/client'
import DataTable from '../components/DataTable'
import { ErrorBox, StatusBadge } from '../components/ui'
import { num, runLabel } from '../format'

const REL = ['unchanged', 'renamed', 'modified', 'relocated', 'split', 'merge', 'complex', 'created', 'removed']
const f3 = (v) => (v == null ? '' : v.toFixed(3))

function Browser({ kind, iso3, versions, latestVersion }) {
  const queryClient = useQueryClient()
  const [p, setP] = useState({ page: 1, version: '', level: '', relationship: '', q: '' })
  const set = (patch) => setP((x) => ({ ...x, ...patch, page: patch.page ?? 1 }))
  const isChanges = kind === 'changes'
  const query = useQuery({
    queryKey: [kind, iso3, p],
    queryFn: () => (isChanges
      ? api.codChanges({ iso3, cod_old_version: p.version, level: p.level, relationship: p.relationship, q: p.q, page: p.page, page_size: 25 })
      : api.codPcodes({ iso3, version: p.version, level: p.level, q: p.q, page: p.page, page_size: 25 })),
    placeholderData: keepPreviousData,
  })
  const pcodeSync = useMutation({
    mutationFn: () => api.syncCountryPcodes(iso3),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['pcodes', iso3] })
      queryClient.invalidateQueries({ queryKey: ['cod-country', iso3] })
    },
  })
  const columns = isChanges
    ? [
        { key: 'adm_level', label: 'Adm', align: 'right' },
        { key: 'cod_old_version', label: 'From' },
        { key: 'cod_old_pcode', label: 'Old P-code', render: (r) => <code>{r.cod_old_pcode}</code> },
        { key: 'cod_old_location_name', label: 'Old name' },
        { key: 'relationship_class', label: 'Change' },
        { key: 'cod_new_pcode', label: `New P-code (${'latest'})`, render: (r) => <code>{r.cod_new_pcode}</code> },
        { key: 'cod_new_location_name', label: 'New name' },
        { key: 'a_in_b', label: 'old in new', align: 'right', render: (r) => f3(r.a_in_b) },
        { key: 'b_in_a', label: 'new in old', align: 'right', render: (r) => f3(r.b_in_a) },
      ]
    : [
        { key: 'version', label: 'Version' },
        { key: 'level', label: 'Adm', align: 'right' },
        { key: 'pcode', label: 'P-code', render: (r) => <code>{r.pcode}</code> },
        { key: 'name', label: 'Name' },
        { key: 'parent_pcode', label: 'Parent', render: (r) => r.parent_pcode && <code>{r.parent_pcode}</code> },
      ]

  return (
    <>
      <div className="filters">
        <label>{isChanges ? 'From version' : 'Version'}
          <select value={p.version} onChange={(e) => set({ version: e.target.value })}>
            <option value="">All</option>
            {versions.map((v) => <option key={v.version} value={v.version}>{v.version}</option>)}
          </select>
        </label>
        <label>Level
          <select value={p.level} onChange={(e) => set({ level: e.target.value })}>
            <option value="">All</option>
            {[1, 2, 3, 4, 5].map((l) => <option key={l} value={l}>admin{l}</option>)}
          </select>
        </label>
        {isChanges && (
          <label>Change
            <select value={p.relationship} onChange={(e) => set({ relationship: e.target.value })}>
              <option value="">Any</option>
              {REL.map((r) => <option key={r} value={r}>{r}</option>)}
            </select>
          </label>
        )}
        <label className="grow">Search
          <input defaultValue={p.q} placeholder="P-code or name" onKeyDown={(e) => e.key === 'Enter' && set({ q: e.target.value })} />
        </label>
        {!isChanges && (
          <button onClick={() => pcodeSync.mutate()} disabled={pcodeSync.isPending}>
            {pcodeSync.isPending ? 'Syncing…' : 'Sync latest'}
          </button>
        )}
      </div>
      <ErrorBox error={query.error} />
      <ErrorBox error={pcodeSync.error} />
      {pcodeSync.isSuccess && (
        <p className="sync-ok">P-code sync completed (HDX and source.coop): +{num(pcodeSync.data.added)} added, ~{num(pcodeSync.data.changed)} changed, −{num(pcodeSync.data.removed)} removed.</p>
      )}
      {isChanges && (
        <p className="muted small"><b>Disclaimer:</b> This change table compares each From version to the Latest version ({latestVersion}).</p>
      )}
      <DataTable columns={columns} rows={query.data?.items || []} total={query.data?.total || 0} page={p.page}
        pageSize={25} loading={query.isFetching} onPage={(n) => set({ page: n })} />
    </>
  )
}

export default function CodCountryPage() {
  const { iso3 } = useParams()
  const [tab, setTab] = useState('changes')
  const { data, isLoading, error } = useQuery({ queryKey: ['cod-country', iso3], queryFn: () => api.codCountry(iso3) })
  if (isLoading) return <div className="page">Loading…</div>
  if (error) return <div className="page"><ErrorBox error={error} /></div>

  const levels = [...new Set(data.versions.flatMap((v) => Object.keys(v.pcodes_by_level)))].sort()
  const latestVersion = data.versions.find((v) => v.status === 'LATEST')?.version || data.versions.at(-1)?.version
  return (
    <div className="page">
      <div className="crumbs"><Link to="/cod">COD versions</Link> / {iso3}</div>
      <h1>{data.country_name} <span className="muted small">{iso3}</span></h1>

      <section className="card">
        <h2>Versions</h2>
        <table className="mini wide">
          <thead>
            <tr>
              <th>Version</th><th>Status</th><th>Valid from</th><th>Valid to</th>
              {levels.map((l) => <th key={l} className="num">admin{l} P-codes</th>)}
              <th>First seen</th><th>Issue</th>
            </tr>
          </thead>
          <tbody>
            {data.versions.map((v) => (
              <tr key={v.version}>
                <td><b>{v.version}</b></td>
                <td><StatusBadge status={v.status} /></td>
                <td>{v.valid_on}</td><td>{v.valid_to || '–'}</td>
                {levels.map((l) => <td key={l} className="num">{num(v.pcodes_by_level[l])}</td>)}
                <td>{v.first_seen_run_id && (v.first_seen_run_id.endsWith('_sync')
                  ? <>Manual sync {runLabel(v.first_seen_run_id)}</>
                  : <Link to={`/runs/${v.first_seen_run_id}`}>{runLabel(v.first_seen_run_id)}</Link>)}</td>
                <td className="small">{v.issue}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <div className="tabs">
        <button className={tab === 'changes' ? 'active' : ''} onClick={() => setTab('changes')}>Change table</button>
        <button className={tab === 'pcodes' ? 'active' : ''} onClick={() => setTab('pcodes')}>P-codes</button>
      </div>
      <Browser key={tab} kind={tab} iso3={iso3} versions={data.versions} latestVersion={latestVersion} />

      {data.changes.length > 0 && (
        <section className="card change-summary">
          <h2>Change table summary <span className="muted small">(old version → latest{data.change_run_id ? <>, as used by run {runLabel(data.change_run_id)}</> : ''})</span></h2>
          <table className="mini wide">
            <thead>
              <tr><th>From</th><th>Adm</th><th className="num">Rows</th>{REL.map((r) => <th key={r} className="num">{r}</th>)}</tr>
            </thead>
            <tbody>
              {data.changes.map((c) => (
                <tr key={`${c.cod_old_version}${c.adm_level}`}>
                  <td>{c.cod_old_version}</td><td>admin{c.adm_level}</td><td className="num">{num(c.total)}</td>
                  {REL.map((r) => <td key={r} className="num">{c[r] ? num(c[r]) : ''}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  )
}
