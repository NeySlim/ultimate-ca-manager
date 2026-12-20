import { useTranslation } from 'react-i18next'
import { RecordList } from '../../../components/atelier'
import { Select, ToggleSwitch, Fold, Notice } from '../../../components/atelier/Form'
import CopyableUrl from '../CopyableUrl'
import MappingEditor from '../MappingEditor'
import RoleMappingEditor from '../RoleMappingEditor'
import LegacyGroupsNotice from './LegacyGroupsNotice'
import ProvisioningNotice, { hasRoleRules } from './ProvisioningNotice'
import TestConnectionButton from './TestConnectionButton'
import SignInTestPanel from './SignInTestPanel'
import SsoSamlIdpFields from './SsoSamlIdpFields'
import { formatDate } from '../../../lib/utils'
import { NAMEID_UNSPECIFIED } from './ssoProviderPayload'
const NAME_ID_FORMATS = [
  { value: NAMEID_UNSPECIFIED, labelKey: 'sso.nameIdUnspecified' },
  { value: 'urn:oasis:names:tc:SAML:2.0:nameid-format:persistent', labelKey: 'sso.nameIdPersistent' },
  { value: 'urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress', labelKey: 'sso.nameIdEmail' },
  { value: 'urn:oasis:names:tc:SAML:2.0:nameid-format:transient', labelKey: 'sso.nameIdTransient' },
]

// Common SAML attribute Names that carry groups, by origin. None is read by default:
// a click adds a visible "→ groups" row the operator saves (or removes) himself.
const SAML_GROUP_SHORTCUTS = [
  { name: 'Role', originKey: 'sso.samlGroupShortcutKeycloakRoles' },
  { name: 'member', originKey: 'sso.samlGroupShortcutKeycloakGroups' },
  { name: 'memberOf', originKey: 'sso.samlGroupShortcutMemberOf' },
  { name: 'urn:oid:1.3.6.1.4.1.5923.1.5.1.1', originKey: 'sso.samlGroupShortcutIsMemberOf' },
]

export default function SsoSamlFields({
  formData,
  handleChange,
  provider,
  testingConnection,
  connectionStatus,
  fetchingMetadata,
  fetchIdpMetadata,
  availableCerts,
  roleOptions,
  defaultRoleOptions,
  customRoles,
  spEntityId,
  spMetadataUrl,
  spOriginUnconfigured,
  samlAcsUrl,
  samlSloUrl,
  handleTestConnection,
  dirty,
}) {
  const { t } = useTranslation()

  return (
    <>
      {spOriginUnconfigured && <Notice tone="warn">{t('sso.spOriginNotConfigured')}</Notice>}
      <Fold title={t('sso.idpSection')} defaultOpen>
        <SsoSamlIdpFields formData={formData} handleChange={handleChange} fetchingMetadata={fetchingMetadata} fetchIdpMetadata={fetchIdpMetadata}>
          <ToggleSwitch checked={formData.saml_sign_requests} onChange={(val) => handleChange('saml_sign_requests', val)}
            label={t('sso.signRequests')} description={t('sso.signRequestsHelp')} />
          <ToggleSwitch checked={formData.saml_allow_idp_initiated} onChange={(val) => handleChange('saml_allow_idp_initiated', val)}
            label={t('sso.allowIdpInitiated')} description={t('sso.allowIdpInitiatedHelp')} />
          <Select id="sso-saml-sp-cert" label={t('sso.spCertificate')} value={formData.saml_sp_cert_source}
            onChange={value => handleChange('saml_sp_cert_source', value)}
            options={availableCerts.length > 0
              ? availableCerts.map(c => ({ value: c.id, label: c.not_after ? `${c.label} (${formatDate(c.not_after)})` : c.label }))
              : [{ value: 'https', label: t('sso.httpsDefault') }]} />
          <Select id="sso-saml-nameid" label={t('sso.nameIdFormat')} value={formData.saml_name_id_format}
            onChange={value => handleChange('saml_name_id_format', value)}
            options={NAME_ID_FORMATS.map(f => ({ value: f.value, label: t(f.labelKey) }))} hint={t('sso.nameIdFormatHelp')} />
        </SsoSamlIdpFields>
        {provider?.id && (
          <TestConnectionButton onClick={handleTestConnection} testing={testingConnection} dirty={dirty} status={connectionStatus} />
        )}
        <SignInTestPanel provider={provider} dirty={dirty} formData={formData} handleChange={handleChange} />
      </Fold>

      <Fold title={t('sso.spSection')}>
        <Notice>{t('sso.spMetadataHelp')}</Notice>
        <div className="field full">
          <RecordList>
            <CopyableUrl label={t('sso.spMetadataXml')} value={spMetadataUrl} description={t('sso.spMetadataXmlDesc')} />
            <CopyableUrl label={t('sso.spEntityId')} value={spEntityId} />
            <CopyableUrl label={t('sso.acsUrl')} value={samlAcsUrl} description={t('sso.acsUrlDesc')} />
            <CopyableUrl label={t('sso.spSloUrl')} value={samlSloUrl} />
          </RecordList>
        </div>
      </Fold>

      <Fold title={t('sso.attributeRoleMappingSection')}>
        <MappingEditor legend={t('sso.attributeMapping')} hint={t('sso.attributeMappingHelp')}
          value={formData.attribute_mapping} onChange={val => handleChange('attribute_mapping', val)}
          keyLabel={t('sso.ssoAttribute')} valueLabel={t('sso.ucmField')} keyPlaceholder="e.g., preferred_username" valuePlaceholder="e.g., username" />
        <LegacyGroupsNotice mapping={formData.attribute_mapping} />
        <div className="field full">
          <span id="sso-saml-shortcuts">{t('sso.samlGroupShortcuts')}</span>
          <div className="row-actions" role="group" aria-labelledby="sso-saml-shortcuts">
            {SAML_GROUP_SHORTCUTS.map(({ name, originKey }) => (
              <button key={name} type="button" className="btn"
                disabled={Object.prototype.hasOwnProperty.call(formData.attribute_mapping || {}, name) || undefined}
                onClick={() => handleChange('attribute_mapping', { ...(formData.attribute_mapping || {}), [name]: 'groups' })}>
                <span className="mono">{name}</span>
                <span className="muted">{t(originKey)}</span>
              </button>
            ))}
          </div>
        </div>
        <RoleMappingEditor legend={t('sso.roleMapping')} hint={t('sso.roleMappingHelp')}
          value={formData.role_mapping} onChange={val => handleChange('role_mapping', val)}
          keyLabel={t('sso.externalGroup')} keyPlaceholder="e.g., pki-admins" roleOptions={roleOptions} customRoles={customRoles} />
      </Fold>

      <Fold title={t('sso.provisioningSection')} defaultOpen={!hasRoleRules(formData.role_mapping)}>
        <ProvisioningNotice formData={formData} />
        <Select id="sso-saml-default-role" label={t('sso.defaultRole')} value={formData.default_role} onChange={value => handleChange('default_role', value)} options={defaultRoleOptions} />
        <ToggleSwitch checked={formData.auto_create_users} onChange={(val) => handleChange('auto_create_users', val)} label={t('sso.autoCreateUsers')} />
        <ToggleSwitch checked={formData.auto_update_users} onChange={(val) => handleChange('auto_update_users', val)} label={t('sso.autoUpdateUsers')} />
        <ToggleSwitch checked={formData.sync_role_on_login} onChange={(val) => handleChange('sync_role_on_login', val)}
          label={t('sso.syncRoleOnLogin')} description={t('sso.syncRoleOnLoginHelp')} />
      </Fold>
    </>
  )
}
