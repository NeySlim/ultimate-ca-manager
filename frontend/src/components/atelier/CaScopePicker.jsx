/**
 * The CAs of a role's or a group's scope (#464): a box per CA, each root followed by the CAs under
 * it, as the certificates' CA filter groups them. A CA does not cover its child CAs: « Add its
 * child CAs » checks every CA below it once. A CA of the scope the list does not hold stays listed.
 */
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { caForest, caLabel } from '../../lib/caScope'
import { formatDate } from '../../lib/utils'

// Homonyms (a renewed CA keeps its name) get their expiry, then the end of their serial number
function distinctLabels(cas) {
  const count = (keyOf) => cas.reduce((m, c) => m.set(keyOf(c), (m.get(keyOf(c)) || 0) + 1), new Map())
  const names = count(caLabel)
  const dated = (c) => (c.valid_to ? `${caLabel(c)} · ${formatDate(c.valid_to, { time: false })}` : caLabel(c))
  const dates = count(dated)
  const serial = (c) => (c.serial_number ? `…${String(c.serial_number).replace(/:/g, '').slice(-8)}` : `#${c.id}`)
  return new Map(cas.map((c) => [c.id, names.get(caLabel(c)) < 2 ? caLabel(c) : dates.get(dated(c)) < 2 ? dated(c) : `${dated(c)} · ${serial(c)}`]))
}

// The hierarchies holding a CA of the scope as it opened come first; a click never reorders them
function heldFirst(rows, held) {
  const trees = []
  for (const row of rows) {
    if (row.depth === 0) trees.push([])
    trees[trees.length - 1].push(row)
  }
  const holds = (tree) => tree.some((r) => held.has(r.ca.id))
  return [...trees.filter(holds), ...trees.filter((tree) => !holds(tree))].flat()
}

export function CaScopePicker({ cas = [], value = [], onChange, disabled, label, id }) {
  const { t } = useTranslation()
  const opened = useRef(new Set(value))
  const rows = heldFirst(caForest(cas), opened.current)
  const chosen = new Set(value)
  const known = new Set(cas.map((c) => c.id))
  const labels = distinctLabels(cas)
  const unknown = value.filter((caId) => !known.has(caId))
  const set = (ids) => onChange?.([...new Set(ids)].sort((a, b) => a - b))
  const toggle = (caId) => set(chosen.has(caId) ? value.filter((x) => x !== caId) : [...value, caId])
  return (
    <div className="scope-cas" role="group" aria-label={label} id={id}>
      <p className="small muted" aria-live="polite">{t('rbac.scope.chosen', { count: value.length })}</p>
      <ul className="scope-ca-list">
        {rows.map(({ ca, depth, below }) => {
          const name = labels.get(ca.id)
          const missing = below.filter((x) => !chosen.has(x))
          return (
            <li key={ca.id} style={{ '--depth': depth }}>
              <label><input type="checkbox" checked={chosen.has(ca.id)} disabled={disabled} onChange={() => toggle(ca.id)} /><span>{name}</span></label>
              {below.length > 0 && !disabled && (
                <button type="button" className="text-link" disabled={!missing.length || undefined}
                  aria-label={t('rbac.scope.addChildrenOf', { name })} onClick={() => set([...value, ...below])}>
                  {t('rbac.scope.addChildren')}
                </button>
              )}
            </li>
          )
        })}
        {unknown.map((caId) => (
          <li key={`unknown-${caId}`} style={{ '--depth': 0 }}>
            <label><input type="checkbox" checked disabled={disabled} onChange={() => toggle(caId)} /><span>{t('rbac.scope.unknownCa', { id: caId })}</span></label>
          </li>
        ))}
      </ul>
    </div>
  )
}
