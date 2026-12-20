import { useTranslation } from 'react-i18next'
import { Btn } from '../../../components/atelier'
import { Input, Select, ToggleSwitch, Fold } from '../../../components/atelier/Form'
import RoleMappingEditor from '../RoleMappingEditor'
import ProvisioningNotice, { hasRoleRules } from './ProvisioningNotice'
import MappingTestResult from './MappingTestResult'
import TestConnectionButton from './TestConnectionButton'
import SsoLdapConnectionFields from './SsoLdapConnectionFields'
import { applyLdapDirectory } from './ssoPresets'

export default function SsoLdapFields({
  formData,
  handleChange,
  provider,
  testingConnection,
  connectionStatus,
  testMappingUsername,
  setTestMappingUsername,
  testingMapping,
  testMappingResult,
  handleTestConnection,
  dirty,
  handleTestMapping,
  roleOptions,
  defaultRoleOptions,
  customRoles,
  setFormData,
  secretProps,
}) {
  const { t } = useTranslation()

  const handleDirectoryType = (value) => {
    setFormData(prev => applyLdapDirectory(prev, value))
  }

  return (
    <>
      <Fold title={t('sso.connectionSection')} defaultOpen>
        <Select id="sso-ldap-directory" label={t('sso.directoryType')} value={formData._directoryType || 'custom'} onChange={handleDirectoryType}
          options={[
            { value: 'openldap', label: t('sso.ldapTypes.openldap') },
            { value: 'ad', label: t('sso.ldapTypes.activeDirectory') },
            { value: 'custom', label: t('common.custom') },
          ]} />
        <SsoLdapConnectionFields part="connection" formData={formData} handleChange={handleChange} provider={provider} secretProps={secretProps} />
        {provider?.id && (
          <TestConnectionButton onClick={handleTestConnection} testing={testingConnection} dirty={dirty} status={connectionStatus} />
        )}
      </Fold>

      <Fold title={t('sso.userSearchSection')}>
        <SsoLdapConnectionFields part="users" formData={formData} handleChange={handleChange} />
      </Fold>

      <Fold title={t('sso.groupsRolesSection')}>
        {/* Default-deny: the groups a user must belong to */}
        <Input id="sso-ldap-required-groups" full label={t('sso.requiredGroups')} value={formData.ldap_required_groups || ''}
          onChange={e => handleChange('ldap_required_groups', e.target.value)} placeholder={t('sso.requiredGroupsPlaceholder')}
          hint={t('sso.requiredGroupsHelp')} />
        <SsoLdapConnectionFields part="groups" formData={formData} handleChange={handleChange} />
        <Select id="sso-ldap-default-role" label={t('sso.defaultRole')} value={formData.default_role}
          onChange={value => handleChange('default_role', value)} options={defaultRoleOptions} />
        <RoleMappingEditor legend={t('sso.roleMapping')} hint={t('sso.roleMappingHelp')}
          value={formData.role_mapping} onChange={val => handleChange('role_mapping', val)}
          keyLabel={t('sso.externalGroup')} keyPlaceholder="e.g., pki-admins" roleOptions={roleOptions} customRoles={customRoles} />
        {provider?.id && (
          <>
            <div className="settings-test">
              <Input id="sso-test-mapping-user" label={t('sso.testMapping')} hint={t('sso.testMappingDesc')} value={testMappingUsername}
                onChange={e => setTestMappingUsername(e.target.value)} placeholder={t('sso.testMappingUserPlaceholder')} />
              <Btn icon="users" onClick={handleTestMapping} disabled={testingMapping || !testMappingUsername.trim() || undefined}>
                {testingMapping ? t('common.testing') : t('sso.testMappingRun')}
              </Btn>
            </div>
            {testMappingResult && <MappingTestResult result={testMappingResult} />}
          </>
        )}
      </Fold>

      <Fold title={t('sso.provisioningSection')} defaultOpen={!hasRoleRules(formData.role_mapping)}>
        <ProvisioningNotice formData={formData} />
        <ToggleSwitch checked={formData.auto_create_users} onChange={(val) => handleChange('auto_create_users', val)} label={t('sso.autoCreateUsers')} />
        <ToggleSwitch checked={formData.auto_update_users} onChange={(val) => handleChange('auto_update_users', val)} label={t('sso.autoUpdateUsers')} />
        <ToggleSwitch checked={formData.sync_role_on_login} onChange={(val) => handleChange('sync_role_on_login', val)}
          label={t('sso.syncRoleOnLogin')} description={t('sso.syncRoleOnLoginHelp')} />
      </Fold>
    </>
  )
}
