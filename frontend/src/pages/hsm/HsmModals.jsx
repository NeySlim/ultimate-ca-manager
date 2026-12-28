/** The dialogs of the HSM page: a provider's connection and a key generated on it. */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { FormModal, Input, SecretInput, Select, Textarea, ToggleSwitch } from '../../components/atelier/Form'
import { Icon } from '../../components/atelier'
import { BrainpoolNotice, UntestedKeyNotice } from '../../components/BrainpoolNotice'
import { KEY_GROUPS, listAlgorithms } from '../../lib/keyAlgorithms'
import { useKeyPlatform } from '../../lib/policyAlgorithms'
import { secretInputProps } from '../../lib/secretTarget'

export const PROVIDER_TYPES = [
  { value: 'pkcs11', label: 'PKCS#11 (Local HSM)' },
  { value: 'aws-cloudhsm', label: 'AWS CloudHSM' },
  { value: 'azure-keyvault', label: 'Azure Key Vault' },
  { value: 'google-kms', label: 'Google Cloud KMS' },
  { value: 'openbao', label: 'OpenBao / Vault Transit' },
]

/** The PKCS#11 dependencies the host lacks, in the mockup's warning notice. */
export function Pkcs11Notice({ status }) {
  const { t } = useTranslation()
  return (
    <div className="notice warn" id="hsm-pkcs11-notice">
      <Icon name="warning" />
      <span>
        <strong>{t('hsm.pkcs11Unavailable')}</strong>
        {!status.pkcs11_installed && <> {t('hsm.pkcs11Missing')}.</>}
        {!status.softhsm_found && <> {t('hsm.softhsmMissing')}.</>}
        {status.install_command && <> <span className="mono">{status.install_command}</span></>}
      </span>
    </div>
  )
}

// Per type: the saved credential and the form fields it stays with (as on the server)
const SECRET_TARGETS = {
  pkcs11: ['pkcs11_pin', ['pkcs11_library_path', 'pkcs11_token_label', 'pkcs11_slot_id']],
  'aws-cloudhsm': ['aws_crypto_password', ['aws_cluster_id', 'aws_crypto_user']],
  'azure-keyvault': ['azure_client_secret', ['azure_vault_url', 'azure_tenant_id', 'azure_client_id']],
  openbao: ['openbao_token', ['openbao_url', 'openbao_mount_path', 'openbao_namespace',
    'openbao_tls_skip_verify']],
}

export const HSM_CERTIFICATIONS = ['cc-eal4+', 'eucc-high', 'fips-140-3-l3', 'fips-140-2-l3', 'other']

export function ProviderModal({ provider, hsmStatus, onSave, onClose }) {
  const { t } = useTranslation()
  const [formData, setFormData] = useState({
    name: provider?.name || '',
    provider_type: provider?.provider_type || 'pkcs11',
    call_timeout: provider?.call_timeout ?? '',
    pkcs11_library_path: provider?.pkcs11_library_path || '',
    pkcs11_slot_id: provider?.pkcs11_slot_id ?? '',
    pkcs11_pin: provider?.pkcs11_pin || '',
    pkcs11_token_label: provider?.pkcs11_token_label || '',
    aws_cluster_id: provider?.aws_cluster_id || '',
    aws_crypto_user: provider?.aws_crypto_user || '',
    aws_crypto_password: provider?.aws_crypto_password || '',
    azure_vault_url: provider?.azure_vault_url || '',
    azure_tenant_id: provider?.azure_tenant_id || '',
    azure_client_id: provider?.azure_client_id || '',
    azure_client_secret: provider?.azure_client_secret || '',
    gcp_project_id: provider?.gcp_project_id || '',
    gcp_location: provider?.gcp_location || 'global',
    gcp_keyring: provider?.gcp_keyring || '',
    gcp_credentials_json: provider?.gcp_credentials_json || '',
    openbao_url: provider?.openbao_url || '',
    openbao_token: provider?.openbao_token || '',
    openbao_mount_path: provider?.openbao_mount_path || 'transit',
    openbao_namespace: provider?.openbao_namespace || '',
    openbao_tls_skip_verify: provider?.openbao_tls_skip_verify ?? false,
    certification: provider?.certification || '',
  })

  const handleChange = (field, value) => setFormData(prev => ({ ...prev, [field]: value }))

  // The form as loaded: what the saved credential was saved for
  const [savedForm] = useState(formData)
  const [secretField, targetFields] = SECRET_TARGETS[formData.provider_type] || []
  const secretTarget = secretField ? {
    saved: savedForm, current: formData, fields: targetFields, secret: formData[secretField],
    secretSaved: provider?.[secretField] === '***',
  } : null
  const secretProps = (field) => (field === secretField ? secretInputProps(t, secretTarget) : {})

  const buildPayload = () => {
    const config = {}
    if (formData.provider_type === 'pkcs11') {
      config.module_path = formData.pkcs11_library_path
      config.token_label = formData.pkcs11_token_label
      config.user_pin = formData.pkcs11_pin
      if (formData.pkcs11_slot_id !== '') config.slot_index = formData.pkcs11_slot_id
    } else if (formData.provider_type === 'aws-cloudhsm') {
      config.module_path = formData.pkcs11_library_path || '/opt/cloudhsm/lib/libcloudhsm_pkcs11.so'
      config.hsm_user = formData.aws_crypto_user
      config.hsm_password = formData.aws_crypto_password
      config.cluster_id = formData.aws_cluster_id
      config.token_label = formData.pkcs11_token_label
    } else if (formData.provider_type === 'azure-keyvault') {
      config.vault_url = formData.azure_vault_url
      config.tenant_id = formData.azure_tenant_id
      config.client_id = formData.azure_client_id
      config.client_secret = formData.azure_client_secret
    } else if (formData.provider_type === 'google-kms') {
      config.project_id = formData.gcp_project_id
      config.location = formData.gcp_location
      config.key_ring = formData.gcp_keyring
      // '***' keeps the stored key; left out, the saved config has none and the
      // provider uses the server's default credentials
      if (formData.gcp_credentials_json) config.service_account_json = formData.gcp_credentials_json
    } else if (formData.provider_type === 'openbao') {
      config.url = formData.openbao_url
      config.token = formData.openbao_token
      config.mount_path = formData.openbao_mount_path || 'transit'
      if (formData.openbao_namespace) config.namespace = formData.openbao_namespace
      config.tls_skip_verify = formData.openbao_tls_skip_verify
    }
    if (formData.call_timeout !== '') config.call_timeout = Number(formData.call_timeout)
    // '' clears the declaration on the server
    return { name: formData.name, type: formData.provider_type, config, certification: formData.certification }
  }

  return (
    <FormModal
      open={true}
      onClose={onClose}
      title={provider ? t('hsm.editProvider') : t('hsm.newProvider')}
      size="lg"
      onSubmit={() => onSave(buildPayload())}
      submitLabel={provider ? t('common.save') : t('common.create')}
    >
      <Input id="hsm-provider-name" label={t('common.providerName')} value={formData.name} onChange={e => handleChange('name', e.target.value)} required full={!!provider} data-autofocus="" />
      {!provider && (
        <Select id="hsm-provider-type" label={t('common.providerType')} value={formData.provider_type} onChange={value => handleChange('provider_type', value)} options={PROVIDER_TYPES} />
      )}

      {formData.provider_type === 'pkcs11' && (
        <>
          {hsmStatus && !hsmStatus.ready && <Pkcs11Notice status={hsmStatus} />}
          <Input id="hsm-pkcs11-library" label={t('hsm.pkcs11Config.libraryPath')} full value={formData.pkcs11_library_path} onChange={e => handleChange('pkcs11_library_path', e.target.value)} placeholder={t('hsm.pkcs11Config.libraryPathPlaceholder')} />
          <Input id="hsm-pkcs11-slot" label={t('hsm.pkcs11Config.slotId')} type="number" value={formData.pkcs11_slot_id} onChange={e => handleChange('pkcs11_slot_id', e.target.value ? parseInt(e.target.value) : '')} />
          <Input id="hsm-pkcs11-token" label={t('hsm.pkcs11Config.tokenLabel')} value={formData.pkcs11_token_label} onChange={e => handleChange('pkcs11_token_label', e.target.value)} />
          <SecretInput id="hsm-pkcs11-pin" label={t('hsm.pkcs11Config.pin')} full value={formData.pkcs11_pin === '***' ? '' : (formData.pkcs11_pin || '')} onChange={e => handleChange('pkcs11_pin', e.target.value)} hasExistingValue={provider?.pkcs11_pin === '***'} {...secretProps('pkcs11_pin')} />
        </>
      )}

      {formData.provider_type === 'aws-cloudhsm' && (
        <>
          <Input id="hsm-aws-cluster" label={t('hsm.awsConfig.clusterId')} value={formData.aws_cluster_id} onChange={e => handleChange('aws_cluster_id', e.target.value)} />
          <Input id="hsm-aws-token" label={t('hsm.pkcs11Config.tokenLabel')} value={formData.pkcs11_token_label} onChange={e => handleChange('pkcs11_token_label', e.target.value)} />
          <Input id="hsm-aws-user" label={t('hsm.awsConfig.cryptoUser')} value={formData.aws_crypto_user} onChange={e => handleChange('aws_crypto_user', e.target.value)} />
          <SecretInput id="hsm-aws-password" label={t('hsm.awsConfig.cryptoPassword')} value={formData.aws_crypto_password === '***' ? '' : (formData.aws_crypto_password || '')} onChange={e => handleChange('aws_crypto_password', e.target.value)} hasExistingValue={provider?.aws_crypto_password === '***'} {...secretProps('aws_crypto_password')} />
        </>
      )}

      {formData.provider_type === 'azure-keyvault' && (
        <>
          <Input id="hsm-azure-vault" label={t('hsm.azureConfig.vaultUrl')} full value={formData.azure_vault_url} onChange={e => handleChange('azure_vault_url', e.target.value)} placeholder={t('hsm.azureConfig.vaultUrlPlaceholder')} />
          <Input id="hsm-azure-tenant" label={t('hsm.azureConfig.tenantId')} value={formData.azure_tenant_id} onChange={e => handleChange('azure_tenant_id', e.target.value)} />
          <Input id="hsm-azure-client" label={t('common.clientId')} value={formData.azure_client_id} onChange={e => handleChange('azure_client_id', e.target.value)} />
          <SecretInput id="hsm-azure-secret" label={t('common.clientSecret')} full value={formData.azure_client_secret === '***' ? '' : (formData.azure_client_secret || '')} onChange={e => handleChange('azure_client_secret', e.target.value)} hasExistingValue={provider?.azure_client_secret === '***'} {...secretProps('azure_client_secret')} />
        </>
      )}

      {formData.provider_type === 'google-kms' && (
        <>
          <Input id="hsm-gcp-project" label={t('hsm.gcpConfig.projectId')} value={formData.gcp_project_id} onChange={e => handleChange('gcp_project_id', e.target.value)} />
          <Input id="hsm-gcp-location" label={t('hsm.gcpConfig.location')} value={formData.gcp_location} onChange={e => handleChange('gcp_location', e.target.value)} />
          <Input id="hsm-gcp-keyring" label={t('hsm.gcpConfig.keyRing')} full value={formData.gcp_keyring} onChange={e => handleChange('gcp_keyring', e.target.value)} />
          <Textarea
            id="hsm-gcp-credentials"
            label={t('hsm.gcpConfig.credentialsJson')}
            mono
            rows={4}
            value={formData.gcp_credentials_json === '***' ? '' : formData.gcp_credentials_json}
            onChange={e => handleChange('gcp_credentials_json', e.target.value || (provider?.gcp_credentials_json === '***' ? '***' : ''))}
            placeholder='{"type":"service_account", ...}'
            disabled={provider?.gcp_credentials_json === '***' && !formData.gcp_credentials_json}
            helperText={provider?.gcp_credentials_json === '***' ? t('hsm.gcpConfig.credentialsJsonStored') : t('hsm.gcpConfig.credentialsJsonHelp')}
          />
          {provider?.gcp_credentials_json === '***' && (
            <ToggleSwitch
              checked={!formData.gcp_credentials_json}
              onChange={(val) => handleChange('gcp_credentials_json', val ? '' : '***')}
              label={t('hsm.gcpConfig.useDefaultCredentials')}
            />
          )}
        </>
      )}

      {formData.provider_type === 'openbao' && (
        <>
          <Input id="hsm-openbao-url" label={t('hsm.openbaoConfig.url')} full value={formData.openbao_url} onChange={e => handleChange('openbao_url', e.target.value)} placeholder="https://openbao.example.com:8200" required />
          <SecretInput id="hsm-openbao-token" label={t('hsm.openbaoConfig.token')} full value={formData.openbao_token === '***' ? '' : (formData.openbao_token || '')} onChange={e => handleChange('openbao_token', e.target.value)} hasExistingValue={provider?.openbao_token === '***'} {...secretProps('openbao_token')} />
          <Input id="hsm-openbao-mount" label={t('hsm.openbaoConfig.mountPath')} value={formData.openbao_mount_path} onChange={e => handleChange('openbao_mount_path', e.target.value)} placeholder="transit" />
          <Input id="hsm-openbao-namespace" label={t('hsm.openbaoConfig.namespace')} value={formData.openbao_namespace} onChange={e => handleChange('openbao_namespace', e.target.value)} placeholder={t('common.optional')} />
          <ToggleSwitch
            checked={formData.openbao_tls_skip_verify}
            onChange={(val) => handleChange('openbao_tls_skip_verify', val)}
            label={t('hsm.openbaoConfig.tlsSkipVerify')}
          />
        </>
      )}

      <Input id="hsm-call-timeout" label={t('hsm.callTimeout')} full type="number" min={1} max={120} step="any" value={formData.call_timeout} placeholder="15"
        onChange={e => handleChange('call_timeout', e.target.value)} helperText={t('hsm.callTimeoutHint')} hintMode="inline" />
      <Select
        id="hsm-certification"
        full
        label={t('hsm.certification.label')}
        value={formData.certification}
        onChange={value => handleChange('certification', value)}
        options={[{ value: '', label: t('hsm.certification.notDeclared') }, ...HSM_CERTIFICATIONS.map(v => ({ value: v, label: t(`hsm.certification.values.${v}`) }))]}
        helperText={t('hsm.certification.hint')} hintMode="inline"
      />
    </FormModal>
  )
}

// Symmetric keys are not in the key registry
const AES_ALGORITHMS = ['AES-128', 'AES-256']
const AES_GROUP = 'aes'

export function KeyModal({ provider, onSave, onClose }) {
  const { t } = useTranslation()
  const platform = useKeyPlatform()
  const providerType = provider?.provider_type ?? ''
  const asymmetric = listAlgorithms({ generate: true, provider: providerType, ...platform })
  const groupOptions = [
    ...KEY_GROUPS.filter(g => asymmetric.some(a => a.group === g.id)).map(g => ({ value: g.id, label: t(g.labelKey) })),
    { value: AES_GROUP, label: t('common.keyGroups.aes') },
  ]
  const algorithmsOf = (group) => (group === AES_GROUP
    ? AES_ALGORITHMS
    : asymmetric.filter(a => a.group === group).map(a => a.label))

  const [formData, setFormData] = useState(() => ({
    label: '',
    group: groupOptions[0].value,
    algorithm: algorithmsOf(groupOptions[0].value)[0],
    purpose: 'signing',
    extractable: false,
  }))
  // The policy answer can withdraw the group picked before it (ML-DSA in FIPS mode)
  const groupGone = !groupOptions.some(g => g.value === formData.group)
  useEffect(() => {
    if (groupGone) {
      setFormData(f => ({ ...f, group: groupOptions[0].value, algorithm: algorithmsOf(groupOptions[0].value)[0] }))
    }
  }, [groupGone]) // eslint-disable-line react-hooks/exhaustive-deps

  const handleSubmit = () => {
    onSave({
      label: formData.label,
      algorithm: formData.algorithm,
      purpose: formData.purpose,
      extractable: formData.extractable,
    })
  }

  return (
    <FormModal
      open={true}
      onClose={onClose}
      title={t('hsm.generateHsmKey')}
      size="md"
      onSubmit={handleSubmit}
      submitLabel={t('common.generate')}
    >
      <Input id="hsm-key-label" label={t('hsm.keyLabel')} full value={formData.label} onChange={e => setFormData({...formData, label: e.target.value})} required placeholder={t('hsm.keyLabelPlaceholder')} data-autofocus="" />
        <Select
          id="hsm-key-group"
          label={t('common.keyType')}
          value={formData.group}
          onChange={value => setFormData({ ...formData, group: value, algorithm: algorithmsOf(value)[0] })}
          options={groupOptions}
        />
        <Select
          id="hsm-key-algorithm"
          label={t('common.keySize')}
          value={formData.algorithm}
          onChange={value => setFormData({ ...formData, algorithm: value })}
          options={algorithmsOf(formData.group).map(label => ({ value: label, label }))}
          after={<><BrainpoolNotice atelier label={formData.algorithm} /><UntestedKeyNotice atelier label={formData.algorithm} provider={providerType} /></>}
        />
      <Select id="hsm-key-purpose" full label={t('common.purpose')} value={formData.purpose} onChange={value => setFormData({...formData, purpose: value})} options={[{ value: 'signing', label: t('hsm.purposes.caSigning') }, { value: 'encryption', label: t('common.smtpEncryption') }, { value: 'wrapping', label: t('hsm.purposes.general') }, { value: 'all', label: t('common.all') }]} />
    </FormModal>
  )
}
