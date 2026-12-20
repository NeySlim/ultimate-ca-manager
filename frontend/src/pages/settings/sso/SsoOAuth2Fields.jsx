import { useTranslation } from 'react-i18next'
import { Select, ToggleSwitch, SegmentedField, Fold } from '../../../components/atelier/Form'
import MappingEditor from '../MappingEditor'
import RoleMappingEditor from '../RoleMappingEditor'
import LegacyGroupsNotice from './LegacyGroupsNotice'
import ProvisioningNotice, { hasRoleRules } from './ProvisioningNotice'
import TestConnectionButton from './TestConnectionButton'
import SignInTestPanel from './SignInTestPanel'
import SsoOAuth2ConnectionFields from './SsoOAuth2ConnectionFields'

export default function SsoOAuth2Fields({
  formData,
  handleChange,
  provider,
  testingConnection,
  connectionStatus,
  oauth2Preset,
  applyOAuth2Preset,
  roleOptions,
  defaultRoleOptions,
  customRoles,
  oauthCallbackUrl,
  handleTestConnection,
  dirty,
  secretProps,
}) {
  const { t } = useTranslation()

  return (
    <>
      <Fold title={t('sso.oauth2Preset')} defaultOpen>
        <SegmentedField id="sso-oauth2-preset" label={t('sso.oauth2Preset')} hint={t('sso.oauth2PresetHelp')}
          options={[
            { value: 'custom', label: t('sso.oauth2PresetCustom') },
            { value: 'azure', label: t('sso.oauthProviders.azure') },
            { value: 'google', label: t('sso.oauthProviders.google') },
            { value: 'github', label: t('sso.oauthProviders.github') },
          ]}
          pressed={(p) => oauth2Preset === p} onPick={applyOAuth2Preset} />
      </Fold>

      <Fold title={t('sso.connectionSection')} defaultOpen>
        <SsoOAuth2ConnectionFields formData={formData} handleChange={handleChange} provider={provider} secretProps={secretProps}
          oauth2Preset={oauth2Preset} callbackUrl={oauthCallbackUrl} withTenants />
        {provider?.id && (
          <TestConnectionButton onClick={handleTestConnection} testing={testingConnection} dirty={dirty} status={connectionStatus} />
        )}
        <SignInTestPanel provider={provider} dirty={dirty} formData={formData} handleChange={handleChange} />
      </Fold>

      <Fold title={t('sso.attributeRoleMappingSection')}>
        <MappingEditor legend={t('sso.attributeMapping')} hint={t('sso.attributeMappingHelp')}
          value={formData.attribute_mapping} onChange={val => handleChange('attribute_mapping', val)}
          keyLabel={t('sso.ssoAttribute')} valueLabel={t('sso.ucmField')} keyPlaceholder="e.g., preferred_username" valuePlaceholder="e.g., username" />
        <LegacyGroupsNotice mapping={formData.attribute_mapping} />
        <RoleMappingEditor legend={t('sso.roleMapping')} hint={t('sso.roleMappingHelp')}
          value={formData.role_mapping} onChange={val => handleChange('role_mapping', val)}
          keyLabel={t('sso.externalGroup')} keyPlaceholder="e.g., pki-admins" roleOptions={roleOptions} customRoles={customRoles} />
      </Fold>

      <Fold title={t('sso.provisioningSection')} defaultOpen={!hasRoleRules(formData.role_mapping)}>
        <ProvisioningNotice formData={formData} />
        <Select id="sso-oauth2-default-role" label={t('sso.defaultRole')} value={formData.default_role} onChange={value => handleChange('default_role', value)} options={defaultRoleOptions} />
        <ToggleSwitch checked={formData.auto_create_users} onChange={(val) => handleChange('auto_create_users', val)} label={t('sso.autoCreateUsers')} />
        <ToggleSwitch checked={formData.auto_update_users} onChange={(val) => handleChange('auto_update_users', val)} label={t('sso.autoUpdateUsers')} />
        <ToggleSwitch checked={formData.sync_role_on_login} onChange={(val) => handleChange('sync_role_on_login', val)}
          label={t('sso.syncRoleOnLogin')} description={t('sso.syncRoleOnLoginHelp')} />
      </Fold>
    </>
  )
}
