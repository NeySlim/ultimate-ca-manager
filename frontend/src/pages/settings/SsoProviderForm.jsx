import { useState, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn } from '../../components/atelier'
import { Input, ToggleSwitch } from '../../components/atelier/Form'
import { ssoService, rolesService } from '../../services'
import { ssoTestPassed } from './sso/ssoTestVerdict'
import { useNotification } from '../../contexts'
import { secretInputProps, secretRequiredForTarget } from '../../lib/secretTarget'
import SsoLdapFields from './sso/SsoLdapFields'
import SsoOAuth2Fields from './sso/SsoOAuth2Fields'
import SsoSamlFields from './sso/SsoSamlFields'
import { initialSsoForm, ssoPayload, SSO_SECRET_TARGETS } from './sso/ssoProviderPayload'
import { applyOAuth2Preset as withOAuth2Preset } from './sso/ssoPresets'

export default function SsoProviderForm({ provider, forcedType, onSave, onCancel }) {
  const { t } = useTranslation()
  const { showSuccess, showError } = useNotification()
  const [formData, setFormData] = useState(() => initialSsoForm(provider, forcedType))
  // The form as loaded: what the saved secret was saved for
  const [savedForm] = useState(formData)
  const [fetchingMetadata, setFetchingMetadata] = useState(false)
  const [availableCerts, setAvailableCerts] = useState([])
  const [spInfo, setSpInfo] = useState(null)
  const [testingConnection, setTestingConnection] = useState(false)
  const [connectionStatus, setConnectionStatus] = useState(null)
  const [testingMapping, setTestingMapping] = useState(false)
  const [testMappingUsername, setTestMappingUsername] = useState('')
  const [testMappingResult, setTestMappingResult] = useState(null)
  const [oauth2Preset, setOauth2Preset] = useState('custom')

  // Custom role names offered in the role mapping; the list stays empty if the user cannot read roles
  const [customRoles, setCustomRoles] = useState([])
  useEffect(() => {
    let cancelled = false
    Promise.resolve(rolesService.listRoles())
      .then(res => { if (!cancelled) setCustomRoles((res?.data || []).filter(r => !r.is_system).map(r => r.name).filter(Boolean)) })
      .catch(() => {})
    return () => { cancelled = true }
  }, [])

  useEffect(() => {
    if (formData.provider_type === 'saml') {
      ssoService.getSamlCertificates()
        .then(res => {
          const certs = res.data || res
          setAvailableCerts(Array.isArray(certs) ? certs : [])
        })
        .catch(() => setAvailableCerts([]))
      ssoService.getSamlSpInfo()
        .then(res => setSpInfo(res.data || res))
        .catch(() => setSpInfo(null))
    }
  }, [formData.provider_type])

  const handleChange = (field, value) => {
    setFormData(prev => ({ ...prev, [field]: value }))
  }

  const fetchIdpMetadata = async () => {
    if (!formData.saml_metadata_url) return
    setFetchingMetadata(true)
    try {
      const response = await ssoService.fetchIdpMetadata(formData.saml_metadata_url, {
        provider_id: provider?.id,
        verify_ssl: formData.saml_verify_ssl,
        ca_bundle: formData.saml_ca_bundle || undefined,
      })
      const meta = response.data
      setFormData(prev => ({
        ...prev,
        saml_entity_id: meta.entity_id || prev.saml_entity_id,
        saml_sso_url: meta.sso_url || prev.saml_sso_url,
        saml_slo_url: meta.slo_url || prev.saml_slo_url,
        saml_certificate: meta.certificate || prev.saml_certificate,
      }))
      showSuccess(t('sso.metadataFetched'))
    } catch (err) {
      showError(err.message || t('sso.metadataFetchFailed'))
    } finally {
      setFetchingMetadata(false)
    }
  }

  const handleTestConnection = async () => {
    if (!provider?.id) return
    setTestingConnection(true)
    setConnectionStatus(null)
    try {
      // A pass is the answer's verdict, as on the provider list, not the absence of an HTTP error
      const response = await ssoService.testProvider(provider.id)
      if (ssoTestPassed(response)) {
        setConnectionStatus('success')
        showSuccess(t('sso.testConnectionSuccess'))
      } else {
        setConnectionStatus('error')
        showError(response?.data?.message || t('sso.testConnectionFailed'))
      }
    } catch (err) {
      setConnectionStatus('error')
      showError(err.message || t('sso.testConnectionFailed'))
    } finally {
      setTestingConnection(false)
    }
  }

  const handleTestMapping = async () => {
    if (!provider?.id || !testMappingUsername.trim()) return
    setTestingMapping(true)
    setTestMappingResult(null)
    try {
      const res = await ssoService.testMapping(provider.id, testMappingUsername.trim())
      setTestMappingResult(res.data || res)
    } catch (err) {
      showError(err.message || t('sso.testMappingFailed'))
    } finally {
      setTestingMapping(false)
    }
  }

  const [secretKey, targetFields] = SSO_SECRET_TARGETS[formData.provider_type] || []
  // The CA bundle loads empty and is sent only when typed, so typing it is the change
  const secretTarget = secretKey && provider ? {
    saved: savedForm, current: formData, fields: targetFields,
    secret: formData[secretKey], secretSaved: Boolean(provider[secretKey]),
  } : null

  const handleSubmit = (e) => {
    e.preventDefault()
    if (secretTarget && secretRequiredForTarget(secretTarget)) {
      showError(t('common.secretRequiredForTarget'))
      return
    }
    onSave(ssoPayload(formData))
  }

  // Switching preset first puts back what the previous one set and nobody changed since
  const applyOAuth2Preset = (preset) => {
    const previous = oauth2Preset
    setOauth2Preset(preset)
    setFormData(prev => withOAuth2Preset(prev, previous, preset))
  }

  const baseUrl = window.location.origin
  // The SAML URLs as the server computes them; the page origin until they load.
  const spEntityId = spInfo?.entity_id || `${baseUrl}/api/v2/sso`
  const samlAcsUrl = spInfo?.acs_url || `${baseUrl}/api/v2/sso/callback/saml`
  const samlSloUrl = spInfo?.slo_url || `${baseUrl}/api/v2/sso/callback/saml`
  const oauthCallbackUrl = `${baseUrl}/api/v2/sso/callback/oauth2`

  const roleOptions = [
    { value: 'admin', label: t('common.admin') },
    { value: 'operator', label: t('common.operator') },
    { value: 'auditor', label: t('common.auditor') },
    { value: 'viewer', label: t('common.viewer') },
    { value: 'none', label: t('common.noAccess') },
  ]

  const isLdap = formData.provider_type === 'ldap'
  const isOauth2 = formData.provider_type === 'oauth2'
  const isSaml = formData.provider_type === 'saml'

  // '' refuses whom no rule matches: named apart from No access, which signs in without rights
  // No default role: refused unless a rule matches; a new account under a rule without base role gets Viewer
  const defaultRoleOptions = [{ value: '', label: t('sso.defaultRoleNone') }, ...roleOptions]

  // A sign-in test runs on the saved provider: the screen says so when the form differs
  const dirty = JSON.stringify(formData) !== JSON.stringify(savedForm)

  const sharedProps = { formData, handleChange, provider, testingConnection, connectionStatus, roleOptions, defaultRoleOptions, customRoles, handleTestConnection, dirty,
    secretProps: secretTarget ? secretInputProps(t, secretTarget) : {} }

  // The mockup's dialog form: the fields in `.form-fields`, each part of the provider folded, then the actions
  return (
    <form onSubmit={handleSubmit}>
      <div className="form-fields">
        <Input id="sso-name" label={t('common.providerName')} value={formData.name} onChange={e => handleChange('name', e.target.value)}
          required placeholder={t('sso.providerNamePlaceholder')} data-autofocus="" />
        <Input id="sso-display-name" label={t('sso.displayName')} value={formData.display_name} onChange={e => handleChange('display_name', e.target.value)}
          placeholder={t('sso.displayNamePlaceholder')} />
        <ToggleSwitch checked={formData.enabled} onChange={(val) => handleChange('enabled', val)} label={t('common.enableProvider')} />
        <ToggleSwitch checked={formData.is_default} onChange={(val) => handleChange('is_default', val)} label={t('sso.isDefault')} />
        <ToggleSwitch checked={formData.enforce_2fa} onChange={(val) => handleChange('enforce_2fa', val)}
          label={t('sso.enforce2fa')} description={t('sso.enforce2faHelp')} />

        {isLdap && (
          <SsoLdapFields
            {...sharedProps}
            testMappingUsername={testMappingUsername}
            setTestMappingUsername={setTestMappingUsername}
            testingMapping={testingMapping}
            testMappingResult={testMappingResult}
            handleTestMapping={handleTestMapping}
            setFormData={setFormData}
          />
        )}

        {isOauth2 && (
          <SsoOAuth2Fields
            {...sharedProps}
            oauth2Preset={oauth2Preset}
            applyOAuth2Preset={applyOAuth2Preset}
            oauthCallbackUrl={oauthCallbackUrl}
          />
        )}

        {isSaml && (
          <SsoSamlFields
            {...sharedProps}
            fetchingMetadata={fetchingMetadata}
            fetchIdpMetadata={fetchIdpMetadata}
            availableCerts={availableCerts}
            spEntityId={spEntityId}
            spMetadataUrl={spInfo?.metadata_url || `${baseUrl}/api/v2/sso/saml/metadata`}
            spOriginUnconfigured={spInfo ? !spInfo.origin_configured : false}
            samlAcsUrl={samlAcsUrl}
            samlSloUrl={samlSloUrl}
          />
        )}
      </div>

      <div className="modal-actions">
        <button type="button" className="btn" data-action="close-modal" onClick={onCancel}>{t('common.cancel')}</button>
        <Btn type="submit" tone="primary" icon="check">{provider ? t('common.save') : t('common.create')}</Btn>
      </div>
    </form>
  )
}
