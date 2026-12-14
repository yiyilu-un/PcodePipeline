import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import DataTable from '../components/DataTable'
import { ErrorBox } from '../components/ui'
import { num, runLabel } from '../format'

const PAGE_SIZE = 25

export default function HpcPage() {
  const queryClient = useQueryClient()
  const [sp, setSp] = useSearchParams()
  const params = Object.fromEntries(sp.entries())
  const page = Number(params.page || 1)
  const sort = params.sort || 'plan_year'
  const dir = params.dir || 'desc'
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

  const list = useQuery({
    queryKey: ['hpc', params],
    queryFn: () => api.hpc({ ...params, page, page_size: PAGE_SIZE, sort, dir }),
    placeholderData: keepPreviousData,
  })
  const sync = useMutation({
    mutationFn: api.syncHpc,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['hpc'] }),
  })
  const filters = list.data?.filters
  const selectedCountries = params.country ? params.country.split(',') : []
  const toggleCountry = (country) => {
    const next = selectedCountries.includes(country)
      ? selectedCountries.filter((value) => value !== country)
      : [...selectedCountries, country]
    set({ country: next.join(',') })
  }
  const match = list.data?.match
  // missing param = the server's defaults; 'none' = nothing selected
  const selectedClasses = params.classes != null
    ? params.classes.split(',').filter((c) => c && c !== 'none')
    : match?.default_classes || []
  const toggleClass = (cls) => {
    const next = selectedClasses.includes(cls) ? selectedClasses.filter((c) => c !== cls) : [...selectedClasses, cls]
    set({ classes: next.length ? next.join(',') : 'none' })
  }
  const columns = [
    { key: 'plan_year', label: 'Plan year', align: 'right' },
    { key: 'country', label: 'Country' },
    { key: 'cluster', label: 'Cluster' },
    { key: 'hpc_location_name', label: 'Location' },
    { key: 'hpc_pcode', label: 'HPC P-code', render: (row) => row.hpc_pcode && <code>{row.hpc_pcode}</code> },
    { key: 'onegms_mapped', label: 'Matched to OneGMS', render: (row) => <span className={row.onegms_mapped ? 'mapped-yes' : 'mapped-no'}>{row.onegms_mapped ? 'Matched' : 'Not matched'}</span> },
    { key: 'onegms_new_code', label: 'Final suggested P-code (COD)', render: (row) => row.onegms_new_code && <code>{row.onegms_new_code}</code> },
    { key: 'onegms_new_name', label: 'Final suggested name (COD)' },
    { key: 'adm_level', label: 'Adm', align: 'right' },
    { key: 'severity', label: 'Severity', align: 'right' },
    { key: 'ic_severity', label: 'IC severity', align: 'right' },
    { key: 'people_in_need', label: 'People in need', align: 'right', render: (row) => num(row.people_in_need) },
    { key: 'people_targeted', label: 'Targeted', align: 'right', render: (row) => num(row.people_targeted) },
    { key: 'people_reached', label: 'Reached', align: 'right', render: (row) => num(row.people_reached) },
    { key: 'global_cluster_name', label: 'Global cluster' },
    { key: 'valid_from_run_id', label: 'Valid from', render: (row) => row.valid_from_run_id?.endsWith('_sync')
      ? `Manual sync ${runLabel(row.valid_from_run_id)}` : runLabel(row.valid_from_run_id) },
  ]

  return (
    <div className="page">
      <h1>HPC severity <button onClick={() => sync.mutate()} disabled={sync.isPending}>{sync.isPending ? 'Syncing…' : 'Sync latest'}</button></h1>
      <p className="lead">Current records from <a href="https://pfbi-webjob-contribution-prod-g7b3h4b9ftfahnbk.eastus2-01.azurewebsites.net/download/hpc/hpc.csv">HPC hpc.csv</a>.</p>
      {match && (
        <div className="card match-rule">
          <b>Match rule:</b> an HPC row is matched when its HPC P-code equals the <b>Final suggested P-code (COD)</b> of a
          location in run {match.run_id ? runLabel(match.run_id) : '–'} (Locations page) that has OneGMS lines with{' '}
          <b>allocation year = plan year</b>, and whose <b>COD change</b> is one of:
          <div className="class-options">
            {match.all_classes.map((cls) => (
              <label key={cls}>
                <input type="checkbox" checked={selectedClasses.includes(cls)} onChange={() => toggleClass(cls)} />
                {cls}
              </label>
            ))}
            {params.classes != null && <button className="link" onClick={() => set({ classes: '' })}>Reset to default</button>}
          </div>
          <span className="muted small">The Final suggested name (COD) is filled from the same location.</span>
        </div>
      )}
      <ErrorBox error={sync.error} />
      {sync.isSuccess && (
        <p className="sync-ok">Sync completed: {num(sync.data.rows)} source rows; +{num(sync.data.added)} added, ~{num(sync.data.changed)} changed, −{num(sync.data.removed)} removed.</p>
      )}
      <div className="filters">
        <label>Plan year
          <select value={params.year || ''} onChange={(event) => set({ year: event.target.value })}>
            <option value="">All</option>
            {(filters?.years || []).map((year) => <option key={year} value={year}>{year}</option>)}
          </select>
        </label>
        <div className="country-filter">
          <span>Country</span>
          <details>
            <summary>{selectedCountries.length === 0 ? 'All countries'
              : selectedCountries.length === 1 ? selectedCountries[0] : `${selectedCountries.length} countries selected`}</summary>
            <div className="country-options">
              {selectedCountries.length > 0 && <button className="link" onClick={() => set({ country: '' })}>Clear selection</button>}
              {(filters?.countries || []).map((country) => (
                <label key={country}>
                  <input type="checkbox" checked={selectedCountries.includes(country)} onChange={() => toggleCountry(country)} />
                  {country}
                </label>
              ))}
            </div>
          </details>
        </div>
        <label>Cluster
          <select value={params.cluster || ''} onChange={(event) => set({ cluster: event.target.value })}>
            <option value="">All</option>
            {(filters?.clusters || []).map((cluster) => <option key={cluster} value={cluster}>{cluster}</option>)}
          </select>
        </label>
        <label>Admin level
          <select value={params.level || ''} onChange={(event) => set({ level: event.target.value })}>
            <option value="">All</option>
            {(filters?.levels || []).map((level) => <option key={level} value={level}>admin{level}</option>)}
          </select>
        </label>
        <label>Matched
          <select value={params.mapped || ''} onChange={(event) => set({ mapped: event.target.value })}>
            <option value="">All</option>
            <option value="1">Matched</option>
            <option value="0">Not matched</option>
          </select>
        </label>
        <label className="grow">Search
          <input value={q} onChange={(event) => setQ(event.target.value)} placeholder="P-code, location, country or cluster" />
        </label>
        {sp.size > 0 && <button className="link" onClick={() => { setQ(''); setSp({}) }}>Clear</button>}
      </div>
      <ErrorBox error={list.error} />
      <DataTable columns={columns} rows={list.data?.items || []} total={list.data?.total || 0} page={page}
        pageSize={PAGE_SIZE} sort={sort} dir={dir} loading={list.isFetching}
        onSort={(key) => set({ sort: key, dir: sort === key && dir === 'desc' ? 'asc' : 'desc' })}
        onPage={(nextPage) => set({ page: String(nextPage) }, false)} />
    </div>
  )
}
