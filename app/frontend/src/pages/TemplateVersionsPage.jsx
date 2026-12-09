import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import DataTable from '../components/DataTable'
import { ErrorBox, StatusBadge } from '../components/ui'
import { num, runLabel } from '../format'

const PAGE_SIZE = 25

export default function TemplateVersionsPage() {
  const [sp, setSp] = useSearchParams()
  const params = Object.fromEntries(sp.entries())
  const page = Number(params.page || 1)
  const sort = params.sort || 'pooled_fund_name'
  const dir = params.dir || 'asc'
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

  const runs = useQuery({ queryKey: ['runs'], queryFn: api.runs })
  const list = useQuery({
    queryKey: ['template-versions', params],
    queryFn: () => api.templateVersions({ ...params, page, page_size: PAGE_SIZE, sort, dir }),
    placeholderData: keepPreviousData,
  })
  const data = list.data
  const filters = data?.filters

  const columns = [
    { key: 'pooled_fund_name', label: 'Fund' },
    { key: 'iso3', label: 'ISO3' },
    { key: 'allocation_year', label: 'Allocation Year', align: 'right' },
    { key: 'location_mapped_code', label: 'Template(location_mapped_code)', render: (row) => <b>{row.location_mapped_code}</b> },
    { key: 'candidate_versions', label: 'Candidate COD version(s)' },
    { key: 'mapping_status', label: 'Mapping status', render: (row) => <StatusBadge status={row.mapping_status} /> },
    { key: 'final_cod_version', label: 'Final COD version', render: (row) => <b>{row.final_cod_version}</b> },
    { key: 'latest_cod_version', label: 'Latest COD' },
    { key: 'location_records', label: 'Locations', align: 'right', render: (row) => num(row.location_records) },
    { key: 'pcode_rows', label: 'P-code rows', align: 'right', render: (row) => num(row.pcode_rows) },
    { key: 'note', label: 'Decision note', sortable: false },
  ]

  return (
    <div className="page">
      <h1>OneGMS template versions</h1>
      <p className="lead">How each OneGMS template was matched to candidate COD versions and the final selected version.</p>

      <div className="filters">
        <label>Run
          <select value={params.run || ''} onChange={(event) => set({ run: event.target.value })}>
            <option value="">Latest</option>
            {(runs.data || []).map((run) => <option key={run.id} value={run.id}>{runLabel(run.id)}</option>)}
          </select>
        </label>
        <label>Fund
          <select value={params.fund || ''} onChange={(event) => set({ fund: event.target.value })}>
            <option value="">All</option>
            {(filters?.funds || []).map((fund) => <option key={fund.id} value={fund.id}>{fund.name} ({fund.iso3})</option>)}
          </select>
        </label>
        <label>ISO3
          <select value={params.iso3 || ''} onChange={(event) => set({ iso3: event.target.value })}>
            <option value="">All</option>
            {(filters?.iso3s || []).map((iso3) => <option key={iso3} value={iso3}>{iso3}</option>)}
          </select>
        </label>
        <label>Allocation year
          <select value={params.year || ''} onChange={(event) => set({ year: event.target.value })}>
            <option value="">All</option>
            {(filters?.years || []).map((year) => <option key={year} value={year}>{year}</option>)}
          </select>
        </label>
        <label>Mapping status
          <select value={params.status || ''} onChange={(event) => set({ status: event.target.value })}>
            <option value="">All</option>
            {(filters?.statuses || []).map((status) => <option key={status} value={status}>{status}</option>)}
          </select>
        </label>
        <label className="grow">Search
          <input value={q} onChange={(event) => setQ(event.target.value)} placeholder="fund, template or COD version" />
        </label>
        {sp.size > 0 && <button className="link" onClick={() => { setQ(''); setSp({}) }}>Clear</button>}
      </div>

      <ErrorBox error={list.error} />
      <DataTable columns={columns} rows={data?.items || []} total={data?.total || 0} page={page}
        pageSize={PAGE_SIZE} sort={sort} dir={dir} loading={list.isFetching}
        onSort={(key) => set({ sort: key, dir: sort === key && dir === 'desc' ? 'asc' : 'desc' })}
        onPage={(nextPage) => set({ page: String(nextPage) }, false)} />
    </div>
  )
}
