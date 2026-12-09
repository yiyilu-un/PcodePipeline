import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api, apiUrl } from '../api/client'
import DataTable from '../components/DataTable'
import { ErrorBox, Stat } from '../components/ui'
import { num, runLabel } from '../format'

const PAGE_SIZE = 25
const DEFAULT_GROUP = 'US_Tranche1_2026'

export default function Bdt2Page() {
  const queryClient = useQueryClient()
  const [sp, setSp] = useSearchParams()
  const params = Object.fromEntries(sp.entries())
  const page = Number(params.page || 1)
  const set = (patch, resetPage = true) => {
    const next = { ...params, ...patch, ...(resetPage ? { page: '1' } : {}) }
    Object.keys(next).forEach((key) => (next[key] === '' || next[key] == null) && delete next[key])
    setSp(next)
  }
  const [q, setQ] = useState(params.q || '')
  useEffect(() => {
    const timer = setTimeout(() => q !== (params.q || '') && set({ q }), 350)
    return () => clearTimeout(timer)
  }, [q]) // eslint-disable-line react-hooks/exhaustive-deps
  const [group, setGroup] = useState(params.group || DEFAULT_GROUP)
  const applyGroup = () => group.trim() !== (params.group || DEFAULT_GROUP) && set({ group: group.trim(), fund: '' })

  const query = { ...params, page, page_size: PAGE_SIZE }
  const list = useQuery({ queryKey: ['bdt2', params], queryFn: () => api.bdt2(query), placeholderData: keepPreviousData })
  const [reloading, setReloading] = useState(false)
  const [reloadError, setReloadError] = useState(null)
  const reload = async () => {
    setReloading(true)
    setReloadError(null)
    try {
      await api.bdt2({ ...query, refresh: '1' })
      await queryClient.invalidateQueries({ queryKey: ['bdt2'] })
    } catch (error) {
      setReloadError(error)
    }
    setReloading(false)
  }

  const data = list.data
  const match = data?.match
  const steps = data?.steps
  // missing param = the server's defaults; 'none' = nothing selected
  const selectedClasses = params.classes != null
    ? params.classes.split(',').filter((c) => c && c !== 'none')
    : match?.default_classes || []
  const toggleClass = (cls) => {
    const next = selectedClasses.includes(cls) ? selectedClasses.filter((c) => c !== cls) : [...selectedClasses, cls]
    set({ classes: next.length ? next.join(',') : 'none' })
  }
  const pct = (n) => (steps?.rows ? `${Math.round((100 * n) / steps.rows)}% of rows` : '')
  const dash = <span className="muted">–</span>
  const columns = [
    { key: 'fund', label: 'Fund' },
    { key: 'location_path', label: 'BDT2 location', render: (r) => r.location_path.split('||').join(' > ') },
    { key: 'pcode', label: 'BDT2 P-code', render: (r) => <code>{r.pcode}</code> },
    { key: 'suggested_pcode', label: 'Final suggested OneGMS P-code', render: (r) => r.suggested_pcode ? <code>{r.suggested_pcode}</code> : dash },
    { key: 'suggested_name', label: 'Final suggested OneGMS name', render: (r) => r.suggested_name || dash },
    { key: 'ic_severity', label: 'HPC HNRP IC severity', align: 'right', render: (r) => r.ic_severity ? <b>{r.ic_severity}</b> : dash },
    {
      key: 'match_label', label: 'Match result and reason',
      render: (r) => (
        <>
          <span className={r.match_result === 'matched' ? 'mapped-yes' : 'mapped-no'}>{r.match_label}</span>
          {r.name_check && <span className={`chip${r.name_check === 'Check P-code' ? ' chip-MERGE' : ' chip-NAME_DIFF'}`}> {r.name_check}</span>}
          {(r.match_result !== 'matched' || r.name_check) && <span className="reason-cell">{r.reason}</span>}
        </>
      ),
    },
    { key: 'targeted', label: 'Targeted', align: 'right', render: (r) => num(r.targeted) },
    { key: 'reached', label: 'Reached', align: 'right', render: (r) => num(r.reached) },
  ]
  const exportParams = Object.fromEntries(Object.entries(params).filter(([k]) => !['page', 'sort', 'dir'].includes(k)))

  return (
    <div className="page">
      <h1>BDT2 beneficiaries × HPC severity
        <button onClick={reload} disabled={reloading || list.isFetching}>{reloading ? 'Reloading…' : 'Reload BDT2 data'}</button>
        <a className="button-link" href={apiUrl('/bdt2/export', exportParams)}>Download CSV</a>
      </h1>
      <p className="lead">
        {data ? <>{num(data.source.rows)} locations from the <a href={data.source.url}>BDT2 beneficiary CSV</a>, loaded {data.source.fetched_at.replace('T', ' ')}. Nothing is stored.</> : 'Loading the BDT2 beneficiary data…'}
      </p>

      {match && (
        <div className="card match-rule">
          <b>How a BDT2 row gets its IC severity</b> (exact P-code only, no fuzzy matching)
          <ol>
            <li><b>BDT2 fund + P-code</b> → the OneGMS location with the same pooled fund and OneGMS P-code in run {runLabel(match.run_id)}.</li>
            <li>That location's <b>Final suggested OneGMS P-code</b>, when its COD change is one of:
              <div className="class-options">
                {match.all_classes.map((cls) => (
                  <label key={cls}>
                    <input type="checkbox" checked={selectedClasses.includes(cls)} onChange={() => toggleClass(cls)} />
                    {cls}
                  </label>
                ))}
                {params.classes != null && <button className="link" onClick={() => set({ classes: '' })}>Reset to default</button>}
              </div>
            </li>
            <li>The current <b>HPC</b> row with that P-code and cluster <b>{match.cluster}</b> → <b>IC severity</b>.</li>
          </ol>
        </div>
      )}

      {steps && (
        <div className="stats">
          <Stat label="1. BDT2 locations" value={num(steps.rows)} sub={params.fund ? 'selected fund' : 'all funds'} />
          <Stat label="2. With Final suggested OneGMS P-code" value={num(steps.with_suggested)} sub={pct(steps.with_suggested)} />
          <Stat label="3. With HPC HNRP IC severity" value={num(steps.with_ic)} sub={pct(steps.with_ic)} />
          <Stat label="Matched, but names differ" value={num(steps.name_check)}
            sub={<button className="link" onClick={() => set({ name_check: params.name_check ? '' : '1', result: '' })}>{params.name_check ? 'Show all rows' : 'Show these rows'}</button>} />
        </div>
      )}

      {data && (
        <div className="result-tabs">
          <button className={!params.result ? 'active' : ''} onClick={() => set({ result: '' })}>All</button>
          {data.results.map((r) => (
            <button key={r.code} className={params.result === r.code ? 'active' : ''} onClick={() => set({ result: r.code })}>
              {r.label} <b>{num(r.rows)}</b>
            </button>
          ))}
        </div>
      )}

      <div className="filters">
        <label>BDT2 group
          <input value={group} onChange={(event) => setGroup(event.target.value)} onBlur={applyGroup}
            onKeyDown={(event) => event.key === 'Enter' && applyGroup()} />
        </label>
        <label>Fund
          <select value={params.fund || ''} onChange={(event) => set({ fund: event.target.value })}>
            <option value="">All</option>
            {(data?.filters.funds || []).map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
          </select>
        </label>
        <label className="grow">Search
          <input value={q} onChange={(event) => setQ(event.target.value)} placeholder="P-code, location or fund" />
        </label>
        {sp.size > 0 && <button className="link" onClick={() => { setQ(''); setGroup(DEFAULT_GROUP); setSp({}) }}>Clear</button>}
      </div>
      <ErrorBox error={reloadError || list.error} />
      <DataTable columns={columns} rows={data?.items || []} total={data?.total || 0} page={page}
        pageSize={PAGE_SIZE} sort={params.sort} dir={params.dir || 'asc'} loading={list.isFetching}
        onSort={(key) => set({ sort: key, dir: params.sort === key && params.dir !== 'desc' ? 'desc' : 'asc' })}
        onPage={(nextPage) => set({ page: String(nextPage) }, false)} />
    </div>
  )
}
