/**
 * Server-paged table. columns: [{ key, label, render?, sortable?, align? }]
 * sort / dir / page are controlled by the parent (usually URL search params).
 */
export default function DataTable({ columns, rows, total, page, pageSize, sort, dir, onSort, onPage, onRowClick, loading }) {
  const pages = Math.max(1, Math.ceil((total || 0) / pageSize))
  return (
    <div className="table-wrap">
      <table className={`data-table${loading ? ' is-loading' : ''}`}>
        <thead>
          <tr>
            {columns.map((c) => (
              <th
                key={c.key}
                className={`${c.sortable !== false && onSort ? 'sortable' : ''} ${c.align === 'right' ? 'num' : ''}`}
                onClick={() => c.sortable !== false && onSort?.(c.key)}
              >
                {c.label}
                {sort === c.key && <span className="sort-ind">{dir === 'desc' ? ' ▼' : ' ▲'}</span>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && (
            <tr>
              <td colSpan={columns.length} className="empty">{loading ? 'Loading…' : 'No rows'}</td>
            </tr>
          )}
          {rows.map((r, i) => (
            <tr key={r.id ?? i} onClick={onRowClick ? () => onRowClick(r) : undefined} className={onRowClick ? 'clickable' : ''}>
              {columns.map((c) => (
                <td key={c.key} className={c.align === 'right' ? 'num' : ''}>
                  {c.render ? c.render(r) : r[c.key] ?? ''}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {onPage && (
        <div className="pager">
          <span>{(total || 0).toLocaleString()} rows</span>
          <button disabled={page <= 1} onClick={() => onPage(page - 1)}>‹ Prev</button>
          <span>Page {page} / {pages}</span>
          <button disabled={page >= pages} onClick={() => onPage(page + 1)}>Next ›</button>
        </div>
      )}
    </div>
  )
}
