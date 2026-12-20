/**
 * The fields of a deploy target (#299): SSH/SFTP (account, host with « Cet hôte », port, optional
 * private key) or an HTTP API (#428: method, URL, headers, body template, key sending, TLS anchor).
 * Shared by Paramètres › Déploiement and the deployment assistant.
 */
import { useTranslation } from 'react-i18next'
import { Input, NumberInput, Select, Textarea, ToggleSwitch, ChoiceField } from '../atelier/Form'

const HTTP_TEMPLATE_VARIABLES = [
  'cert_pem', 'key_pem', 'chain_pem', 'fullchain_pem', 'name', 'cn', 'san_dns', 'serial', 'serial_hex',
  'not_before', 'not_after', 'fingerprint_sha256', 'refid', 'certificate_id', 'event',
]
// Literal template syntax passed as values: a {{ }} inside a locale string would be interpolated
const TEMPLATE_HINT_VARS = {
  example: '{{name}}', jsonExample: '{{cert_pem|json}}', jsonstrExample: '{{cn|jsonstr}}', b64Example: '{{cert_pem|b64}}', urlExample: '{{cn|urlencode}}',
}
const HTTP_TEMPLATE_EXAMPLE = '{"name": {{name|json}}, "cert": {{cert_pem|json}}, "chain": {{chain_pem|json}}}'

/**
 * `editing`: the stored target (its header names, the enabled switch); `lockKind`: the kind is fixed
 * (a target once created); `fips`: the generated key is ECDSA P-256; `idPrefix` keeps two forms' ids apart.
 */
export function DeployTargetFields({ form, setForm, editing = null, lockKind = false, fips = false, idPrefix = 'deploy', autoFocus = true }) {
  const { t } = useTranslation()
  const isHttp = form.kind === 'http'
  const id = (name) => `${idPrefix}-${name}`
  const field = (key) => (e) => setForm({ ...form, [key]: e.target.value })
  const clearHeaders = () => setForm({ ...form, http_headers: '', clear_headers: false })
  const removeStoredHeaders = () => setForm({ ...form, http_headers: '', clear_headers: true })
  const applySameHostPreset = () => setForm((current) => ({ ...current, host: '127.0.0.1', username: 'ucm-deploy' }))

  return (
    <>
      {!editing && !lockKind && (
        <ChoiceField name={id('kind')} legend={t('deploy.kind')} value={form.kind} onChange={(kind) => setForm({ ...form, kind })}
          options={['ssh', 'http'].map((kind) => ({ value: kind, label: t(`deploy.kind_${kind}`), hint: t(`deploy.kind_${kind}Hint`) }))} />
      )}
      <Input id={id('name')} label={t('common.name')} value={form.name} onChange={field('name')} required maxLength={120} data-autofocus={autoFocus ? '' : undefined} />
      {!isHttp && (
        <Input id={id('user')} label={t('deploy.sshUser')} value={form.username} onChange={field('username')} required maxLength={120} />
      )}
      {isHttp && (
        <>
          <Select id={id('method')} label={t('deploy.httpMethod')} value={form.http_method} onChange={(v) => setForm({ ...form, http_method: v })}
            options={['POST', 'PUT', 'PATCH'].map((m) => ({ value: m, label: m }))} />
          <Input id={id('url')} full mono label={t('deploy.httpUrl')} type="url" placeholder="https://firewall.example.net/api/trust/cert/add"
            value={form.url} onChange={field('url')} required maxLength={2048} />
          <Textarea id={id('headers')} mono rows={3} spellCheck={false}
            label={editing ? t('deploy.httpHeadersRotate', { count: editing.http_header_names?.length || 0 }) : t('deploy.httpHeaders')}
            placeholder={'Authorization: Bearer ...\nX-Api-Key: ...'} value={form.http_headers} onChange={field('http_headers')}
            hint={editing?.http_header_names?.length > 0 ? (
              <>
                {form.clear_headers
                  ? t('deploy.httpHeadersRemoved')
                  : t('deploy.httpHeadersStored', { names: editing.http_header_names.join(', ') })}
                {' '}
                <button type="button" className="text-link" onClick={form.clear_headers ? clearHeaders : removeStoredHeaders}>
                  {form.clear_headers ? t('deploy.httpHeadersKeep') : t('common.remove')}
                </button>
              </>
            ) : undefined} />
          <Textarea id={id('body')} mono rows={6} spellCheck={false} required label={t('deploy.bodyTemplate')}
            placeholder={HTTP_TEMPLATE_EXAMPLE} value={form.body_template} onChange={field('body_template')}
            hint={<>{t('deploy.bodyTemplateHint', TEMPLATE_HINT_VARS)}{' '}<span className="mono">{HTTP_TEMPLATE_VARIABLES.map((v) => `{{${v}}}`).join(' ')}</span></>} />
          <ToggleSwitch checked={form.allow_private_key} onChange={(v) => setForm({ ...form, allow_private_key: v })}
            label={t('deploy.allowPrivateKey')} description={t('deploy.allowPrivateKeyHint', { keyVariable: '{{key_pem}}' })} />
          <Textarea id={id('tls-ca')} mono rows={3} spellCheck={false} label={t('deploy.tlsCaPem')} placeholder="-----BEGIN CERTIFICATE-----"
            value={form.tls_ca_pem} onChange={field('tls_ca_pem')} hint={t('deploy.tlsCaPemHint')} />
        </>
      )}
      {!isHttp && (
        <>
          <Input id={id('host')} mono label={t('deploy.host')} value={form.host} onChange={field('host')} required maxLength={255}
            hint={<><button type="button" className="text-link" onClick={applySameHostPreset}>{t('deploy.sameHost')}</button>{' '}{t('deploy.sameHostHint')}</>} />
          <NumberInput id={id('port')} label={t('deploy.port')} value={form.port} onChange={field('port')} />
          <Textarea id={id('key')} mono rows={4} spellCheck={false}
            label={editing || lockKind ? t('deploy.privateKeyRotate') : t(fips ? 'deploy.privateKeyOptionalFips' : 'deploy.privateKeyOptional')}
            placeholder={t('deploy.privateKeyPlaceholder')} value={form.private_key} onChange={field('private_key')} />
        </>
      )}
      {editing && (
        <ToggleSwitch checked={form.enabled} onChange={(v) => setForm({ ...form, enabled: v })} label={t('common.enabled')} />
      )}
    </>
  )
}

export default DeployTargetFields
