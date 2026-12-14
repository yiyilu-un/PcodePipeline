import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import DataTable from '../components/DataTable'
import { ErrorBox } from '../components/ui'
import { num } from '../format'

export default function CodPage() {
  const nav = useNavigate()
  const queryClient = useQueryClient()
  const [q, setQ] = useState('')
  const [onlyUsed, setOnlyUsed] = useState(true)
  const { data = [], isLoading, error } = useQuery({ queryKey: ['cod-countries'], queryFn: api.codCountries })
  const sync = useMutation({
    mutationFn: api.syncCod,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['cod-countries'] }),
  })
  const rows = data.filter((c) => (!onlyUsed || c.onegms_locations > 0)
    && (!q || `${c.iso3} ${c.country_name}`.toLowerCase().includes(q.toLowerCase())))

  const columns = [
    { key: 'iso3', label: 'ISO3', render: (r) => <b>{r.iso3}</b> },
    { key: 'country_name', label: 'Country' },
    { key: 'versions', label: 'Versions', align: 'right' },
    { key: 'latest_version', label: 'Latest' },
    { key: 'latest_valid_on', label: 'Latest valid from' },
    { key: 'pcodes_latest', label: 'P-codes (latest)', align: 'right', render: (r) => num(r.pcodes_latest) },
    { key: 'onegms_locations', label: 'OneGMS locations', align: 'right', render: (r) => num(r.onegms_locations) },
    { key: 'issues', label: 'Date issues', align: 'right', render: (r) => (r.issues ? <span className="up">{r.issues}</span> : '') },
  ]

  return (
    <div className="page">
      <h1>COD versions <button onClick={() => sync.mutate()} disabled={sync.isPending}>{sync.isPending ? 'Syncing…' : 'Sync latest'}</button></h1>
      <p className="lead">COD-AB versions per country (HDX), as seen by the ingested runs, with P-codes and the change table.</p>
      <p className="muted small">These are the legacy COD versions (old P-codes, v01, v02, …), frozen since HDX switched to the new P-code format; the pipeline maps to the newest of them. Manual sync refreshes the country crosswalk. P-codes come from <code>flask cod sync-pcode-master</code>; change tables are computed by pipeline runs.</p>
      {sync.isSuccess && (
        <p className="sync-ok">Sync completed: {num(sync.data.versions)} versions across {num(sync.data.countries)} countries; country crosswalk refreshed.</p>
      )}
      <ErrorBox error={sync.error} />
      <div className="filters">
        <label className="grow">Search<input value={q} onChange={(e) => setQ(e.target.value)} placeholder="ISO3 or country" /></label>
        <label className="check"><input type="checkbox" checked={onlyUsed} onChange={(e) => setOnlyUsed(e.target.checked)} /> Only countries in OneGMS</label>
      </div>
      <ErrorBox error={error} />
      <DataTable columns={columns} rows={rows} total={rows.length} loading={isLoading} onRowClick={(r) => nav(`/cod/${r.iso3}`)} />
    </div>
  )
}
