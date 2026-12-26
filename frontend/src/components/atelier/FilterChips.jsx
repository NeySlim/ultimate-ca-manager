/**
 * A filter by state: rounded pills, set in the toolbar beside the search. The underlined tab stays the
 * sign of a view of the page (ViewSwitch), the pill the sign of a filter of the list it stands over.
 */
import { useTranslation } from 'react-i18next'

/**
 * @param {Array<{id: string, label: string, count?: number, warn?: boolean}>} views  the first is « all »;
 *   counts are those of the whole list, not of the search
 * @param {boolean} [busy]  the counts are being read: a bar in their place
 * @param {boolean} [choice]  the values name separate lists, none is « all »: every one stays
 * A state nothing is in is left out, and the group too when a single state holds every row.
 */
export function FilterChips({ views, active, onChange, label, busy = false, choice = false }) {
  const { i18n } = useTranslation()
  const [all, ...states] = views
  const held = choice ? states : states.filter((v) => v.count !== 0 || v.id === active)
  const known = states.every((v) => v.count !== undefined && v.count !== null)
  if (!choice && !busy && active === all.id && known && held.length < 2) return null
  const number = new Intl.NumberFormat(i18n?.language || undefined)
  return (
    <div className="state-chips" role="group" aria-label={label}>
      {[all, ...held].map((v) => (
        <button key={v.id} type="button" className={v.id === active ? 'state-chip active' : 'state-chip'} data-status={v.id}
          aria-pressed={v.id === active} onClick={() => onChange?.(v.id)}>
          {v.warn && <span className="dot warn" aria-hidden="true" />}
          {v.label}
          {Number.isFinite(v.count) && <span className="chip-count">{busy ? <span className="sk sk-num" /> : number.format(v.count)}</span>}
        </button>
      ))}
    </div>
  )
}

export default FilterChips
