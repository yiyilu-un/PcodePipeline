import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import DataTable from '../components/DataTable'
import { ErrorBox, ReasonChips } from '../components/ui'
import { num, reasonLabel, runLabel, usd } from '../format'

const PAGE_SIZE = 25

export default function LocationsPage() {
  const [sp, setSp] = useSearchParams()
  const nav = useNavigate()
  const params = Object.fromEntries(sp.entries())
  const page = Number(params.page || 1)
  const sort = params.sort || 'budget_amount'
  const dir = params.dir || 'desc'

  const set = (patch, resetPage = true) => {
    const next = { ...params, ...patch, ...(resetPage ? { page: '1' } : {}) }
    Object.keys(next).forEach((k) => (next[k] === '' || next[k] == null) && delete next[k])
    setSp(next)
  }

  const [q, setQ] = useState(params.q || '')
  useEffect(() => {
    const t = setTimeout(() => q !== (params.q || '') && set({ q }), 350)
    return () => clearTimeout(t)
  }, [q]) // eslint-disable-line react-hooks/exhaustive-deps

  const runs = useQuery({ queryKey: ['runs'], queryFn: api.runs })
  const filters = useQuery({ queryKey: ['filters', params.run], queryFn: () => api.locationFilters(params.run) })
  const list = useQuery({
    queryKey: ['locations', params],
    queryFn: () => api.locations({ ...params, page, page_size: PAGE_SIZE, sort, dir }),
    placeholderData: keepPreviousData,
  })
  const f = filters.data

  const columns = [
    { key: 'pooled_fund_name', label: 'Fund' },
    { key: 'location_mapped_code', label: 'Template' },
    { key: 'admin_level', label: 'Adm', align: 'right' },
    { key: 'location_name', label: 'OneGMS name', render: (r) => <b>{r.location_name}</b> },
    { key: 'pcode_upgraded', label: 'OneGMS P-code', render: (r) => <code>{r.pcode_upgraded}</code> },
    { key: 'source_version', label: 'Version', render: (r) => r.source_version && <span>{r.source_version} → {r.latest_version}</span> },
    { key: 'relationship_class', label: 'Change' },
    {
      key: 'suggested_pcode', label: 'Suggested latest P-code',
      render: (r) => r.suggested_pcode
        ? <span><code>{r.suggested_pcode}</code> {r.suggested_name}</span>
        : r.n_candidates > 1 ? <span className="muted">{r.n_candidates} candidates</span> : <span className="muted">–</span>,
    },
    { key: 'review_reasons', label: 'Review', render: (r) => <ReasonChips codes={r.review_reasons} /> },
    { key: 'line_count', label: 'Lines', align: 'right', render: (r) => num(r.line_count) },
    { key: 'budget_amount', label: 'Budget', align: 'right', render: (r) => usd(r.budget_amount) },
  ]

  return (
    <div className="page">
      <h1>Locations</h1>
      <p className="lead">Distinct OneGMS locations (fund × template × admin level) and their mapping to the latest COD.</p>

      <div className="filters">
        <label>Run
          <select value={params.run || ''} onChange={(e) => set({ run: e.target.value })}>
            <option value="">Latest</option>
            {(runs.data || []).map((r) => <option key={r.id} value={r.id}>{runLabel(r.id)}</option>)}
          </select>
        </label>
        <label>Fund
          <select value={params.fund || ''} onChange={(e) => set({ fund: e.target.value })}>
            <option value="">All</option>
            {(f?.funds || []).map((x) => <option key={x.id} value={x.id}>{x.name} ({x.iso3})</option>)}
          </select>
        </label>
        <label>Review
          <select value={params.needs_review ?? ''} onChange={(e) => set({ needs_review: e.target.value })}>
            <option value="">All</option>
            <option value="1">Needs review</option>
            <option value="0">Clean</option>
          </select>
        </label>
        <label>Reason
          <select value={params.reason || ''} onChange={(e) => set({ reason: e.target.value })}>
            <option value="">Any</option>
            {(f?.reasons || []).map((x) => <option key={x} value={x}>{reasonLabel(x)}</option>)}
          </select>
        </label>
        <label>Change
          <select value={params.relationship || ''} onChange={(e) => set({ relationship: e.target.value })}>
            <option value="">Any</option>
            {(f?.relationships || []).map((x) => <option key={x} value={x}>{x}</option>)}
          </select>
        </label>
        <label>Level
          <select value={params.level || ''} onChange={(e) => set({ level: e.target.value })}>
            <option value="">Any</option>
            {[1, 2, 3, 4, 5, 6].map((x) => <option key={x} value={x}>admin{x}</option>)}
          </select>
        </label>
        <label className="grow">Search
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="name or P-code" />
        </label>
        {sp.size > 0 && <button className="link" onClick={() => { setQ(''); setSp({}) }}>Clear</button>}
      </div>

      <ErrorBox error={list.error} />
      <DataTable
        columns={columns}
        rows={list.data?.items || []}
        total={list.data?.total || 0}
        page={page}
        pageSize={PAGE_SIZE}
        sort={sort}
        dir={dir}
        loading={list.isFetching}
        onSort={(k) => set({ sort: k, dir: sort === k && dir === 'desc' ? 'asc' : 'desc' })}
        onPage={(p) => set({ page: String(p) }, false)}
        onRowClick={(r) => nav(`/locations/${r.id}`)}
      />
    </div>
  )
}
