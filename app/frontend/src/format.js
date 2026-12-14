const nf = new Intl.NumberFormat('en-US')
const money = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 })

export const num = (v) => (v == null ? '–' : nf.format(v))
export const usd = (v) => (v == null ? '–' : '$' + money.format(v))
export const pct = (a, b) => (!b ? '–' : `${Math.round((100 * a) / b)}%`)

export function runLabel(id) {
  // 20261202_132520 -> 2026-12-02 13:25
  const m = /^(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})/.exec(id || '')
  return m ? `${m[1]}-${m[2]}-${m[3]} ${m[4]}:${m[5]}` : id
}

export function duration(start, end) {
  if (!start || !end) return '–'
  const s = Math.round((new Date(end) - new Date(start)) / 1000)
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`
}

export const REASON_LABELS = {
  NO_COD: 'No COD for country',
  NO_PCODE: 'No P-code in row',
  NO_SOURCE_VERSION: 'No source COD version',
  VERSION_CONFLICT: 'Source version differs by year',
  LEVEL_MISSING: 'Admin level missing in latest COD',
  NOT_IN_LATEST: 'P-code not in latest COD',
  NO_COMPARISON: 'No version comparison',
  NO_CHANGE_ROW: 'P-code not in change table',
  REMOVED: 'Removed',
  MERGE: 'Merge',
  SPLIT_UNRESOLVED: 'Split (unresolved)',
  COMPLEX: 'Complex change',
  NAME_DIFF: 'Name differs',
  NAME_MATCH: 'Matched by name',
  OTHER: 'Other',
}
export const reasonLabel = (c) => REASON_LABELS[c] || c

export const FIELD_LABELS = {
  onegms_normalized_pcode: 'OneGMS normalized P-code',
  onegms_normalized_parent_pcode: 'OneGMS normalized parent P-code',
  cod_old_version: 'COD source version',
  cod_new_version: 'COD latest version',
  cod_old_pcode: 'P-code in source COD',
  relationship_class: 'COD change class',
  cod_new_pcode: 'Final suggested P-code (COD)',
  cod_split_pcode: 'COD split placed in',
  n_candidates: 'COD candidates',
  needs_review: 'Needs review',
  review_reasons: 'Review reasons',
  line_count: 'Lines',
  budget_amount: 'Budget',
}
export const fieldLabel = (f) => FIELD_LABELS[f] || f

export function fmtValue(field, v) {
  if (v == null || v === '') return '∅'
  if (field === 'budget_amount') return usd(v)
  if (field === 'needs_review') return v ? 'yes' : 'no'
  if (field === 'review_reasons') return String(v).split(',').map(reasonLabel).join(', ')
  return String(v)
}
