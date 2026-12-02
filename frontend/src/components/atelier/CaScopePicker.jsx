/**
 * The CAs of a role's or a group's scope (#464): a box per CA, each root followed by the CAs under
 * it, as the certificates' CA filter groups them. A CA does not cover its child CAs: « Add its
 * child CAs » checks every CA below it once. A CA of the scope the list does not hold stays listed.
 */
import { useTranslation } from 'react-i18next'
import { caForest, caLabel } from '../../lib/caScope'

export function CaScopePicker({ cas = [], value = [], onChange, disabled, label, id }) {
  const { t } = useTranslation()
  const rows = caForest(cas)
  const chosen = new Set(value)
  const known = new Set(cas.map((c) => c.id))
  const unknown = value.filter((caId) => !known.has(caId))
  const set = (ids) => onChange?.([...new Set(ids)].sort((a, b) => a - b))
  const toggle = (caId) => set(chosen.has(caId) ? value.filter((x) => x !== caId) : [...value, caId])
  return (
    <div className="scope-cas" role="group" aria-label={label} id={id}>
      <ul className="scope-ca-list">
        {rows.map(({ ca, depth, below }) => {
          const name = caLabel(ca)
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
