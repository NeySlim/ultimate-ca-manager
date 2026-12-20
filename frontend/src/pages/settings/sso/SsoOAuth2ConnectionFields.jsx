import { useTranslation } from 'react-i18next'
import { RecordList } from '../../../components/atelier'
import { Input, SecretInput, Textarea, ToggleSwitch, Notice } from '../../../components/atelier/Form'
import CopyableUrl from '../CopyableUrl'
import { hasRoleRules } from './ProvisioningNotice'

/**
 * What an OpenID Connect provider and UCM exchange: client, URLs, issuer, keys and TLS, without a fold
 * or a test. `withTenants` adds Entra's accepted tenants (the full form); `callbackUrl` the redirect URI.
 */
export default function SsoOAuth2ConnectionFields({ formData, handleChange, provider, secretProps, oauth2Preset, callbackUrl, withTenants = false, children }) {
  const { t } = useTranslation()
  // Accepted tenants: Entra multi-tenant only, so shown for its preset or once set
  const hasTenants = !!(formData.oauth2_tenants || '').trim()
  const showTenants = withTenants && (hasTenants || oauth2Preset === 'azure'
    || (formData.oauth2_issuer || '').includes('login.microsoftonline.com'))

  return (
    <>
      <Input id="sso-oauth2-client-id" label={t('common.clientId')} value={formData.oauth2_client_id} onChange={e => handleChange('oauth2_client_id', e.target.value)} />
      <SecretInput id="sso-oauth2-client-secret" label={t('common.clientSecret')} value={formData.oauth2_client_secret}
        onChange={e => handleChange('oauth2_client_secret', e.target.value)} hasExistingValue={!!provider?.oauth2_client_secret} {...secretProps} />
      {['oauth2_auth_url', 'oauth2_token_url', 'oauth2_issuer'].some(k => (formData[k] || '').includes('{tenant}')) && (
        <Notice tone="warn">{t('sso.tenantPlaceholderHint')}</Notice>
      )}
      {children}
      <Input id="sso-oauth2-auth-url" full label={t('sso.authUrl')} value={formData.oauth2_auth_url} onChange={e => handleChange('oauth2_auth_url', e.target.value)} placeholder={t('sso.authUrlPlaceholder')} />
      <Input id="sso-oauth2-token-url" full label={t('sso.tokenUrl')} value={formData.oauth2_token_url} onChange={e => handleChange('oauth2_token_url', e.target.value)} placeholder={t('sso.tokenUrlPlaceholder')} />
      <Input id="sso-oauth2-userinfo-url" full label={t('sso.userinfoUrl')} value={formData.oauth2_userinfo_url} onChange={e => handleChange('oauth2_userinfo_url', e.target.value)} placeholder={t('sso.userinfoUrlPlaceholder')} />
      <Input id="sso-oauth2-scopes" label={t('sso.scopes')} value={formData.oauth2_scopes} onChange={e => handleChange('oauth2_scopes', e.target.value)} placeholder={t('sso.scopesPlaceholder')} />
      <Input id="sso-oauth2-issuer" label={t('sso.oidcIssuer')} value={formData.oauth2_issuer} onChange={e => handleChange('oauth2_issuer', e.target.value)}
        placeholder="https://idp.example.com/realms/main" hint={t('sso.oidcIssuerHelp')} />
      <Input id="sso-oauth2-jwks" full label={t('sso.oidcJwksUri')} value={formData.oauth2_jwks_uri} onChange={e => handleChange('oauth2_jwks_uri', e.target.value)}
        placeholder="https://idp.example.com/.well-known/jwks.json" hint={t('sso.oidcJwksUriHelp')} />
      {showTenants && (
        <Textarea id="sso-oauth2-tenants" label={t('sso.oidcTenants')} value={formData.oauth2_tenants} onChange={e => handleChange('oauth2_tenants', e.target.value)}
          placeholder="00000000-0000-0000-0000-000000000000" rows={3} mono hint={t('sso.oidcTenantsHelp')} />
      )}
      {showTenants && (
        <Textarea id="sso-oauth2-role-tenants" label={t('sso.oidcRoleTenants')} value={formData.oauth2_role_tenants} onChange={e => handleChange('oauth2_role_tenants', e.target.value)}
          placeholder="00000000-0000-0000-0000-000000000000" rows={2} mono hint={t('sso.oidcRoleTenantsHelp')} />
      )}
      {/* With role rules, a tenant whose roles are not honoured is refused at sign-in */}
      {withTenants && hasTenants && hasRoleRules(formData.role_mapping) && !(formData.oauth2_role_tenants || '').trim() && (
        <Notice tone="warn">{t('sso.oidcRoleTenantsNoneWarning')}</Notice>
      )}
      {withTenants && hasTenants && !formData.id_token_verify && <Notice tone="warn">{t('sso.oidcTenantsNeedVerify')}</Notice>}
      <ToggleSwitch checked={formData.id_token_verify} onChange={(val) => handleChange('id_token_verify', val)} label={t('sso.idTokenVerify')} />
      {oauth2Preset === 'github' && <Notice>{t('sso.githubNotOidc')}</Notice>}
      {formData.id_token_verify && !formData.oauth2_issuer && <Notice tone="warn">{t('sso.idTokenVerifyIssuerMissing')}</Notice>}
      {!formData.id_token_verify && <Notice tone="warn">{t('sso.idTokenVerifyWarning')}</Notice>}
      {callbackUrl && (
        <div className="field full">
          <RecordList><CopyableUrl label={t('sso.redirectUri')} value={callbackUrl} /></RecordList>
        </div>
      )}
      <ToggleSwitch checked={formData.oauth2_verify_ssl} onChange={(val) => handleChange('oauth2_verify_ssl', val)} label={t('sso.verifySsl')} />
      {!formData.oauth2_verify_ssl && <Notice tone="warn">{t('sso.sslWarning')}</Notice>}
      {formData.oauth2_verify_ssl && (
        <Textarea id="sso-oauth2-ca-bundle" label={t('sso.caBundleLabel')} value={formData.oauth2_ca_bundle} onChange={e => handleChange('oauth2_ca_bundle', e.target.value)}
          placeholder={'-----BEGIN CERTIFICATE-----\n...'} rows={4} mono hint={t('sso.caBundleHelp')} />
      )}
    </>
  )
}
