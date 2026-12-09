const API_BASE = '/api'

export function apiUrl(path, params) {
  const qs = params
    ? '?' + new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null)).toString()
    : ''
  return `${API_BASE}${path}${qs}`
}

export async function apiGet(path, params) {
  const res = await fetch(apiUrl(path, params), { credentials: 'include' })
  const body = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(body.error || `${res.status} ${res.statusText}`)
  return body
}

export async function apiPost(path) {
  const res = await fetch(`${API_BASE}${path}`, { method: 'POST', credentials: 'include' })
  const body = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(body.error || `${res.status} ${res.statusText}`)
  return body
}

export const api = {
  runs: () => apiGet('/runs'),
  templateVersions: (params) => apiGet('/runs/template-versions', params),
  run: (id) => apiGet(`/runs/${id}`),
  locations: (params) => apiGet('/locations', params),
  locationFilters: (params) => apiGet('/locations/filters', params),
  location: (id) => apiGet(`/locations/${id}`),
  runDiff: (runId, params) => apiGet(`/runs/${runId}/diff`, params),
  hpc: (params) => apiGet('/hpc', params),
  syncHpc: () => apiPost('/hpc/sync'),
  bdt2: (params) => apiGet('/bdt2', params),
  codCountries: () => apiGet('/cod/countries'),
  syncCod: () => apiPost('/cod/sync'),
  codCountry: (iso3) => apiGet(`/cod/countries/${iso3}`),
  syncCountryPcodes: (iso3) => apiPost(`/cod/countries/${iso3}/pcodes/sync`),
  codPcodes: (params) => apiGet('/cod/pcodes', params),
  codChanges: (params) => apiGet('/cod/changes', params),
}
