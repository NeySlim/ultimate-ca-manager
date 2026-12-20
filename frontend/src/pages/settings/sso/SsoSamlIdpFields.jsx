import { useTranslation } from 'react-i18next'
import { Btn } from '../../../components/atelier'
import { Input, Textarea, ToggleSwitch, Notice } from '../../../components/atelier/Form'
import { WithTip } from '../../../components/atelier/HelpTip'
import { hintAsTip } from '../../../components/atelier/hintRule'

/**
 * What UCM copies from a SAML IdP: its metadata URL and the reading of it (unless `metadata` is
 * false), entity ID, SSO and SLO URLs, certificate, then `children`, then the TLS of the reading.
 */
export default function SsoSamlIdpFields({ formData, handleChange, fetchingMetadata, fetchIdpMetadata, metadata = true, children }) {
  const { t } = useTranslation()
  return (
    <>
      {metadata && (
        // The metadata URL and the button that reads it, on one line (the issue form's inline row)
        <div className="field full">
          <WithTip tip={hintAsTip(t('sso.metadataUrlHelp'))} id="hint-sso-saml-metadata" label={t('sso.metadataUrl')} hint={t('sso.metadataUrlHelp')}>
            <label htmlFor="sso-saml-metadata">{t('sso.metadataUrl')}</label>
          </WithTip>
          <div className="inline-row">
            <input id="sso-saml-metadata" value={formData.saml_metadata_url} autoComplete="off" spellCheck={false}
              placeholder="https://idp.example.com/saml/metadata" aria-describedby="hint-sso-saml-metadata"
              onChange={e => handleChange('saml_metadata_url', e.target.value)} />
            <Btn icon="download" onClick={fetchIdpMetadata} disabled={fetchingMetadata || !formData.saml_metadata_url || undefined}>
              {t('sso.fetchMetadata')}
            </Btn>
          </div>
          {!hintAsTip(t('sso.metadataUrlHelp')) && <small id="hint-sso-saml-metadata">{t('sso.metadataUrlHelp')}</small>}
        </div>
      )}
      <Input id="sso-saml-entity" full label={t('sso.entityId')} value={formData.saml_entity_id} onChange={e => handleChange('saml_entity_id', e.target.value)} placeholder="https://idp.example.com/saml/metadata" />
      <Input id="sso-saml-sso-url" label={t('sso.ssoURL')} value={formData.saml_sso_url} onChange={e => handleChange('saml_sso_url', e.target.value)} placeholder="https://idp.example.com/saml/sso" />
      <Input id="sso-saml-slo-url" label={t('sso.sloURL')} value={formData.saml_slo_url} onChange={e => handleChange('saml_slo_url', e.target.value)} placeholder="https://idp.example.com/saml/slo" />
      <Textarea id="sso-saml-certificate" label={t('sso.certificate')} value={formData.saml_certificate} onChange={e => handleChange('saml_certificate', e.target.value)}
        rows={4} placeholder="-----BEGIN CERTIFICATE-----..." mono />
      {children}
      <ToggleSwitch checked={formData.saml_verify_ssl} onChange={(val) => handleChange('saml_verify_ssl', val)} label={t('sso.verifySsl')} />
      {!formData.saml_verify_ssl && <Notice tone="warn">{t('sso.sslWarning')}</Notice>}
      {formData.saml_verify_ssl && (
        <Textarea id="sso-saml-ca-bundle" label={t('sso.caBundleLabel')} value={formData.saml_ca_bundle} onChange={e => handleChange('saml_ca_bundle', e.target.value)}
          placeholder={'-----BEGIN CERTIFICATE-----\n...'} rows={4} mono hint={t('sso.caBundleHelp')} />
      )}
    </>
  )
}
