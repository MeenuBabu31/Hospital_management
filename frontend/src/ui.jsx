import { Activity, ClipboardList } from 'lucide-react'

export function DataTable({ headers, rows, empty }) {
  return <div className="table-wrap">{rows.length ? <table><thead><tr>{headers.map((h, i) => <th key={`${h}-${i}`}>{h}</th>)}</tr></thead><tbody>{rows.map((row, i) => <tr key={i}>{row.map((cell, j) => <td key={j}>{cell}</td>)}</tr>)}</tbody></table> : <Empty text={empty || 'No records to show.'} />}</div>
}
export function Field({ label, children, wide }) { return <label className={`field ${wide ? 'field-wide' : ''}`}><span>{label}</span>{children}</label> }
export function PageHeading({ eyebrow, title, subtitle, actions }) { return <div className="page-heading"><div><span className="eyebrow">{eyebrow}</span><h1>{title}</h1><p>{subtitle}</p></div>{actions && <div className="heading-actions">{actions}</div>}</div> }
export function Status({ value }) { const key = String(value || '').toLowerCase().replace(/_/g, '-'); return <span className={`status status-${key}`}>{String(value || 'Unknown').replace(/_/g, ' ')}</span> }
export function Empty({ text }) { return <div className="empty-state"><span className="empty-symbol"><ClipboardList size={19} /></span><b>{text}</b><small>Try again later or adjust your filters.</small></div> }
export function ErrorPanel({ message }) { return <div className="error-panel"><Activity size={17} /><span>{message}</span></div> }
