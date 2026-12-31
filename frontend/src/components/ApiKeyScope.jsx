import { useTranslation } from 'react-i18next'
import { HelpTip } from './atelier/HelpTip'
import { apiKeyPreset, apiKeyScopeLabel } from '../lib/apiKeyScopes'
import { describePermissions, summarizePermissions } from '../lib/rbacPermissions'

/** The « ? » that lists every permission of a key: when its list is shown in short, or `cut` by its place. */
export function ApiKeyScopeTip({ id, name, permissions, cut = false }) {
  const { t } = useTranslation()
  if (!cut && !summarizePermissions(t, permissions)) return null
  const label = name ? `${t('common.permissions')} (${name})` : t('common.permissions')
  return <HelpTip id={`key-scope-${id}`} label={label}>{describePermissions(t, permissions)}</HelpTip>
}

/** What a key may do, for a table cell: the text gives way first, never its « ? ». */
export default function ApiKeyScope({ id, name, permissions }) {
  const { t } = useTranslation()
  return (
    <span className="key-scope">
      <span className="key-scope-text">{apiKeyScopeLabel(t, permissions)}</span>
      <ApiKeyScopeTip id={id} name={name} permissions={permissions} cut={!apiKeyPreset(permissions)} />
    </span>
  )
}
