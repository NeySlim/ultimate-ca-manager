import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, Facts, Icon } from '../../components/atelier'
import { Breakable } from '../../components/atelier/Breakable'
import { Input, NumberInput, SecretInput, Textarea, ToggleSwitch } from '../../components/atelier/Form'
import { formatDate } from '../../lib/utils'
import { adConnectorsService } from '../../services'
import { useNotification } from '../../contexts'
import { secretInputProps, secretRequiredForTarget } from '../../lib/secretTarget'
import { sectionHint } from '../../components/atelier/sectionHint'
import { realmOfBaseDn } from '../../lib/windowsProfile'

// Rows need a key that survives reordering after a removal; the hostname
// itself can't serve as one while it's still being typed (it's empty, and
// two blank rows would collide).
let nextRowId = 0
const toRows = (servers) => (servers?.length ? servers : ['']).map(value => ({ id: ++nextRowId, value }))

/**
 * The draft of a connector: its fields, its domain controller rows, the last test's results and the
 * rule of the secret by target. `defaults` apply to a new connector; `prefillName` names it after the
 * realm of its base DN until the name is typed.
 */
export function useAdConnectorDraft(config, { defaults = {}, prefillName = false } = {}) {
  const [testResults, setTestResults] = useState(null)
  const [rows, setRows] = useState(() => toRows(config?.servers))
  const [nameTouched, setNameTouched] = useState(Boolean(config?.name))
  const [formData, setFormData] = useState(() => ({
    name: config?.name || '',
    port: config?.port || defaults.port || 389,
    health_probe_interval: config?.health_probe_interval || 120,
    use_ssl: config?.use_ssl ?? defaults.use_ssl ?? false,
    verify_ssl: config?.verify_ssl ?? true,
    ca_bundle: config?.ca_bundle || '',
    base_dn: config?.base_dn || '',
    bind_dn: config?.bind_dn || '',
    bind_password: '',
    enabled: config?.enabled ?? defaults.enabled ?? false,
  }))

  const servers = rows.map(r => r.value.trim()).filter(Boolean)

  const updateField = (field, value) => {
    if (field === 'name') setNameTouched(true)
    setFormData(prev => {
      const next = { ...prev, [field]: value }
      if (field === 'base_dn' && prefillName && !nameTouched) next.name = realmOfBaseDn(value) || ''
      return next
    })
  }

  // Any edit to the server list invalidates the results shown against it --
  // leaving a stale green tick next to a hostname the admin just changed
  // would be worse than showing nothing.
  const updateRow = (id, value) => {
    setRows(prev => prev.map(r => (r.id === id ? { ...r, value } : r)))
    setTestResults(null)
  }
  const removeRow = (id) => {
    setRows(prev => (prev.length > 1 ? prev.filter(r => r.id !== id) : prev))
    setTestResults(null)
  }
  const addRow = () => {
    setRows(prev => [...prev, { id: ++nextRowId, value: '' }])
    setTestResults(null)
  }

  const payload = () => ({ ...formData, name: formData.name.trim(), servers })

  // Dropping a DC sends the password nowhere new; adding one does
  const savedServers = config?.servers || []
  const secretTarget = {
    saved: { ...config, port: config?.port || 389, use_ssl: config?.use_ssl ?? false,
      verify_ssl: config?.verify_ssl ?? true, servers: 'saved' },
    current: { ...formData, servers: servers.some(s => !savedServers.includes(s)) ? 'added' : 'saved' },
    fields: ['servers', 'port', 'use_ssl', 'verify_ssl', 'ca_bundle', 'bind_dn'],
    secret: formData.bind_password,
    secretSaved: Boolean(config?.bind_password),
  }

  return { config, formData, updateField, rows, updateRow, removeRow, addRow, servers, testResults, setTestResults, payload, secretTarget }
}

/**
 * The fields of a connector (name, domain controllers with each one's result, port, TLS, base DN,
 * bind account), shared by the connector dialog and the forest wizard; `children` follow the switches.
 */
export function AdConnectorFields({ draft, idPrefix = 'ad', autoFocus = true, children }) {
  const { t } = useTranslation()
  const { config, formData, updateField, rows, updateRow, removeRow, addRow, servers, testResults, secretTarget } = draft
  // Health comes from the scheduled probe, so it describes the saved
  // config. A row the user has just typed has no health yet, and an edited
  // one's health belongs to the old hostname -- resultFor keys on the
  // hostname, so both simply miss, which is the honest answer.
  const health = config?.health?.servers || {}
  const resultFor = (host) => testResults?.find(r => r.server === host.trim())

  const serversHead = sectionHint({ id: `${idPrefix}-servers`, legend: t('adConnector.servers'), hint: t('adConnector.serversHint') })
  return (
    <>
      <Input id={`${idPrefix}-name`} label={t('adConnector.name')} value={formData.name} onChange={(e) => updateField('name', e.target.value)}
        placeholder={t('adConnector.namePlaceholder')} maxLength={100} required {...(autoFocus ? { 'data-autofocus': '' } : {})} />
      {config?.id && (
        <div className="field full">
          <Facts items={[
            config.realm ? [t('adConnector.realm'), <span key="r" className="mono"><Breakable text={config.realm} /></span>] : { label: t('adConnector.realm'), absent: '—' },
            config.domain_sid ? [t('adConnector.domainSid'), <span key="s" className="mono">{config.domain_sid}</span>]
              : { label: t('adConnector.domainSid'), absent: t('adConnector.domainSidUnknown') },
          ]} />
        </div>
      )}
      <fieldset className="field full" {...serversHead.props}>
        {serversHead.legend}{serversHead.intro}
        <div className="row-list">
          {rows.map((row, index) => {
            const host = row.value.trim()
            const result = host ? resultFor(host) : null
            const probed = !result && host ? health[host] : null
            const state = result ? { ok: result.success, text: result.message }
              : probed ? { ok: probed.healthy, text: probed.healthy ? t('adConnector.healthUp') : t('adConnector.healthDown', { since: formatDate(probed.since) }) }
                : null
            return (
              <div key={row.id}>
                <div className="inline-row">
                  <label className="sr-only" htmlFor={`${idPrefix}-server-${row.id}`}>{`${t('adConnector.servers')} ${index + 1}`}</label>
                  <input id={`${idPrefix}-server-${row.id}`} value={row.value} onChange={(e) => updateRow(row.id, e.target.value)}
                    placeholder={t('adConnector.serverPlaceholder')} required={!servers.length} autoComplete="off" spellCheck={false} />
                  <button type="button" className="icon-btn" aria-label={t('common.remove')} title={t('common.remove')}
                    disabled={rows.length === 1 || undefined} onClick={() => removeRow(row.id)}>
                    <Icon name="close" />
                  </button>
                </div>
                {state && (
                  <p className={`test-result ${state.ok ? 'good' : 'bad'}`}><Icon name={state.ok ? 'check' : 'warning'} /><span>{state.text}</span></p>
                )}
              </div>
            )
          })}
        </div>
        <button type="button" className="btn quiet add-row" onClick={addRow}><Icon name="plus" />{t('adConnector.addServer')}</button>
      </fieldset>

      <NumberInput id={`${idPrefix}-port`} label={t('adConnector.port')} value={formData.port}
        onChange={(e) => updateField('port', parseInt(e.target.value, 10) || 389)} required />
      <NumberInput id={`${idPrefix}-probe`} label={t('adConnector.probeInterval')} value={formData.health_probe_interval}
        onChange={(e) => updateField('health_probe_interval', parseInt(e.target.value, 10) || 120)} hint={t('adConnector.probeIntervalHint')} required />
      <ToggleSwitch checked={formData.use_ssl} onChange={(v) => updateField('use_ssl', v)} label={t('adConnector.useSsl')} />
      <ToggleSwitch checked={formData.verify_ssl} onChange={(v) => updateField('verify_ssl', v)} label={t('adConnector.verifySsl')} />
      {formData.verify_ssl && (
        <Textarea id={`${idPrefix}-ca-bundle`} label={t('adConnector.caBundle')} value={formData.ca_bundle} onChange={(e) => updateField('ca_bundle', e.target.value)}
          rows={3} placeholder="-----BEGIN CERTIFICATE-----" mono />
      )}
      <Input id={`${idPrefix}-base-dn`} full label={t('adConnector.baseDn')} value={formData.base_dn} onChange={(e) => updateField('base_dn', e.target.value)}
        placeholder={t('adConnector.baseDnPlaceholder')} required />
      {/* The switch asks for both, the same rule the API applies. A blank password on a stored
          one means "unchanged", and the save drops it from the payload. */}
      <Input id={`${idPrefix}-bind-dn`} label={t('adConnector.bindDn')} value={formData.bind_dn} onChange={(e) => updateField('bind_dn', e.target.value)}
        placeholder={t('adConnector.bindDnPlaceholder')} required={formData.enabled} />
      <SecretInput id={`${idPrefix}-bind-password`} label={t('adConnector.bindPassword')} value={formData.bind_password}
        onChange={(e) => updateField('bind_password', e.target.value)} required={formData.enabled && !config?.bind_password}
        hasExistingValue={Boolean(config?.bind_password)} {...secretInputProps(t, secretTarget)} />
      <ToggleSwitch checked={formData.enabled} onChange={(v) => updateField('enabled', v)} label={t('common.enabled')} />
      {children}
    </>
  )
}

export default function AdConnectorForm({ config, onSave, onCancel }) {
  const { t } = useTranslation()
  const { showSuccess, showError, showWarning } = useNotification()
  const [testing, setTesting] = useState(false)
  const draft = useAdConnectorDraft(config)
  const { servers, payload, setTestResults, secretTarget } = draft

  const handleSubmit = (e) => {
    e.preventDefault()
    if (secretRequiredForTarget(secretTarget)) {
      showError(t('common.secretRequiredForTarget'))
      return
    }
    const data = payload()
    // Don't send the masked placeholder back if the password is unchanged
    if (config?.id && !data.bind_password) delete data.bind_password
    onSave(data)
  }

  const handleTestConnection = async () => {
    if (!servers.length) return
    setTesting(true)
    setTestResults(null)
    try {
      // Always test the current (possibly unsaved) form values -- testing
      // the saved config here would silently ignore any edit the user just
      // made (e.g. a corrected bind DN) until they hit Save.
      const response = await adConnectorsService.test({ ...payload(), id: config?.id })
      setTestResults(response.data?.servers || null)
      const message = response.data?.message || t('adConnector.testSuccess')
      // A partial pass is not a pass: the connector works today only
      // because the reachable DC happens to be up.
      if (response.data?.partial) showWarning(message)
      else showSuccess(message)
    } catch (error) {
      setTestResults(error.data?.details?.servers || null)
      showError(error.message || t('adConnector.testFailed'))
    } finally {
      setTesting(false)
    }
  }

  // The mockup's dialog form: fields in `.form-fields`, the domain controllers as rows, the test, then the actions
  return (
    <form onSubmit={handleSubmit}>
      <div className="form-fields">
        <AdConnectorFields draft={draft}>
          <div className="settings-test">
            <Btn icon="send" onClick={handleTestConnection} disabled={!servers.length || testing || undefined}>
              {testing ? t('common.testing') : t('adConnector.testConnection')}
            </Btn>
          </div>
        </AdConnectorFields>
      </div>

      <div className="modal-actions">
        <button type="button" className="btn" data-action="close-modal" onClick={onCancel}>{t('common.cancel')}</button>
        <Btn type="submit" tone="primary" icon="check">{t('common.save')}</Btn>
      </div>
    </form>
  )
}
