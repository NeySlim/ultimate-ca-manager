/**
 * Permissions as the group dialog grants them: one row per named resource, the read, write and delete
 * columns (then any other action), a cell only where the action is offered. Read only by default
 * (allowed or not, as the mockup's userPermsPanel() flags them); a caller may draw editable cells and
 * a leading column (`lead`: its header and its cell per resource). `granted` may answer 'scoped': held on
 * some CAs only (#464), flagged apart.
 */
import { useTranslation } from 'react-i18next'
import { Icon } from './Icon'
import { groupPermissions, permissionActions, ACTION_LABEL_KEYS } from '../../lib/rbacPermissions'

export function PermissionGrid({ permissions = [], granted = () => false, label, labelledBy, lead, cell }) {
  const { t } = useTranslation()
  // A wildcard grants through `granted`; it is no resource of its own
  const offered = permissions.filter((p) => !String(p).includes('*'))
  const resources = groupPermissions(offered)
  const actions = permissionActions(offered)
  const actionName = (a) => (ACTION_LABEL_KEYS[a] ? t(ACTION_LABEL_KEYS[a]) : a)
  const flag = (perm) => {
    const held = granted(perm)
    if (held === 'scoped') {
      return <span className="flag scoped" title={t('rbac.scope.selectedCas')}><Icon name="shield" /><span aria-hidden="true">{t('rbac.scope.cell')}</span><span className="sr-only">{t('rbac.scope.selectedCas')}</span></span>
    }
    return held
      ? <span className="flag"><Icon name="check" /><span className="sr-only">{t('users.allowed')}</span></span>
      : <span className="flag muted"><Icon name="block" /><span className="sr-only">{t('users.notAllowed')}</span></span>
  }
  return (
    <div className="compare-scroll">
      <table className="compare-table group-perms" aria-label={labelledBy ? undefined : label} aria-labelledby={labelledBy}>
        <thead>
          <tr>
            <th scope="col">{t('groups.resource')}</th>
            {lead && <th scope="col">{lead.label}</th>}
            {actions.map((a) => <th key={a} scope="col">{actionName(a)}</th>)}
          </tr>
        </thead>
        <tbody>
          {resources.map((r) => {
            const name = r.labelKey ? t(r.labelKey) : r.label
            return (
              <tr key={r.key}>
                <th scope="row">{name}</th>
                {lead && <td>{lead.cell({ resource: r, name })}</td>}
                {actions.map((a) => {
                  const perm = `${a}:${r.key}`
                  if (!r.permissions.includes(perm)) return <td key={a} />
                  return <td key={a}>{cell ? cell({ perm, action: a, actionName: actionName(a), resource: r, resourceName: name }) : flag(perm)}</td>
                })}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

/**
 * A grid cell in three states (#464): the box grants the permission, the CA button limits it to the
 * holder's CAs. `state`: 'none', 'all' or 'scoped'; `scopable` false draws the box alone, `reserve` keeps
 * the button's room so the boxes of a column line up.
 */
export function ScopeCell({ state, scopable, reserve, onChange, disabled, label, limitLabel, title }) {
  const { t } = useTranslation()
  const held = state !== 'none'
  return (
    <span className="scope-cell">
      <input type="checkbox" checked={held} disabled={disabled} aria-label={label} title={title}
        onChange={() => onChange(held ? 'none' : 'all')} />
      {scopable && (
        <button type="button" className="scope-toggle" aria-pressed={state === 'scoped'} aria-label={limitLabel}
          title={t(state === 'scoped' ? 'rbac.scope.selectedCas' : 'rbac.scope.allCas')} disabled={disabled || !held || undefined}
          onClick={() => onChange(state === 'scoped' ? 'all' : 'scoped')}>
          <span aria-hidden="true">{t('rbac.scope.cell')}</span>
        </button>
      )}
      {!scopable && reserve && <span className="scope-toggle-slot" aria-hidden="true" />}
    </span>
  )
}
