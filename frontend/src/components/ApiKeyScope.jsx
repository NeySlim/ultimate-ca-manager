import { useTranslation } from 'react-i18next'
import { HelpTip } from './atelier/HelpTip'
import { apiKeyScopeLabel } from '../lib/apiKeyScopes'
import { describePermissions, summarizePermissions } from '../lib/rbacPermissions'

/** The « ? » that lists every permission of a key whose list is shown in short; nothing for the others. */
export function ApiKeyScopeTip({ id, permissions }) {
  const { t } = useTranslation()
  if (!summarizePermissions(t, permissions)) return null
  return <HelpTip id={`key-scope-${id}`} label={t('common.permissions')}>{describePermissions(t, permissions)}</HelpTip>
}

/** What a key may do, for a table cell: the text gives way first, never its « ? ». */
export default function ApiKeyScope({ id, permissions }) {
  const { t } = useTranslation()
  return (
    <span className="key-scope">
      <span className="key-scope-text">{apiKeyScopeLabel(t, permissions)}</span>
      <ApiKeyScopeTip id={id} permissions={permissions} />
    </span>
  )
}
