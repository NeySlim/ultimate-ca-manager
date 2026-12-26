import { useTranslation } from 'react-i18next'
import { Btn, Pill, RecordList, RecordRow, SkeletonPanel } from '../../components/atelier'
import { SettingsGroup } from '../../components/atelier/SettingsView'
import RowActions from '../../components/settings/RowActions'

const TYPES = [
  { type: 'ldap', labelKey: 'sso.ldap', descKey: 'sso.providerDescriptions.ldap' },
  { type: 'oauth2', labelKey: 'sso.oauth2', descKey: 'sso.providerDescriptions.oauth2' },
  { type: 'saml', labelKey: 'sso.saml', descKey: 'sso.providerDescriptions.saml' },
]

/**
 * The mockup's SSO section holds one OpenID Connect provider; the product has one per protocol,
 * listed as the mockup's records: the protocol and its provider, its state, then its actions.
 * Configurer and Reprendre open the setup wizard; both wait for a list read without error (`ssoReady`).
 */
export default function SsoSection({ ssoProviders, ssoLoading, ssoReady = false, ssoTesting, handleSsoWizard, handleSsoEdit, handleSsoToggle, handleSsoTest, setSsoConfirmDelete, hasPermission }) {
  const { t } = useTranslation()
  // Test, enable and edit write a provider (write:sso), deleting one is delete:sso
  const canWrite = hasPermission('write:sso')
  const canDelete = hasPermission('delete:sso')
  if (ssoLoading) return <SkeletonPanel label={t('common.loading')} />
  return (
    <SettingsGroup legend={t('sso.configuredProviders')} grid={false} wide>
      <RecordList columns>
        {TYPES.map(({ type, labelKey, descKey }) => {
          const label = t(labelKey)
          const provider = ssoProviders.find(p => p.provider_type === type)
          const resume = { id: 'resume', icon: 'right', label: t('sso.wizard.resume'), disabled: !ssoReady, onClick: () => handleSsoWizard(type, provider) }
          const test = { id: 'test', icon: 'send', label: t('sso.testConnection'), disabled: ssoTesting, onClick: () => handleSsoTest(provider) }
          // A provider left off is most often one whose setup was not finished
          const actions = provider ? (canWrite || canDelete) && (
            <RowActions name={label} main={canWrite && (provider.enabled ? test : resume)} more={[
              canWrite && !provider.enabled && test,
              canWrite && { id: 'edit', icon: 'settings', label: t('common.edit'), onClick: () => handleSsoEdit(provider) },
              canWrite && { id: 'toggle', icon: provider.enabled ? 'block' : 'check', label: t(provider.enabled ? 'sso.disable' : 'sso.enable'), write: true, onClick: () => handleSsoToggle(provider) },
              canDelete && { id: 'delete', icon: 'close', label: t('common.delete'), write: true, danger: true, onClick: () => setSsoConfirmDelete(provider) },
            ]} />
          ) : hasPermission('admin:system') && (
            <Btn icon="plus" onClick={() => handleSsoWizard(type)} disabled={!ssoReady || undefined}>{t('sso.configure')}</Btn>
          )
          return (
            <RecordRow key={type} title={label}
              meta={provider ? (provider.display_name || provider.name) : t(descKey)}
              badge={provider ? (
                <span className="row-actions">
                  <Pill tone={provider.enabled ? 'good' : 'muted'} label={provider.enabled ? t('common.enabled') : t('common.disabled')} />
                  {provider.is_default && <Pill icon="pin" label={t('sso.default')} />}
                </span>
              ) : <Pill tone="muted" label={t('sso.notConfigured')} />}
              action={actions || null} />
          )
        })}
      </RecordList>
    </SettingsGroup>
  )
}
