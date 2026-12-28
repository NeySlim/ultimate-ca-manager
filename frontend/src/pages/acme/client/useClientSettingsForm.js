import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNotification } from '../../../contexts'
import { acmeService } from '../../../services'
import { useEdits } from '../../../hooks/useSaveParts'
import { parseDnsUpdatePort } from '../dnsUpdatePort'

// Bounds of the integer settings, as the server checks them (contracts/setting_bounds.json)
export const BOUNDS = { renewal_days: [1, 60], dns_propagation_timeout: [0, 3600], dns_propagation_delay: [0, 300], tls_alpn_port: [1, 65535] }
const BOOLS = ['renewal_enabled', 'verify_ssl', 'debug_logging', 'allow_loopback_upstream', 'proxy_verify_ssl', 'proxy_prune_replaced_certificates']
const TEXTS = ['environment', 'email', 'dns01_resolver_mode', 'dns01_nameservers', 'key_type', 'account_key_type']
const PROXY_KEYS = ['proxy_acme_account_id', 'proxy_verify_ssl', 'proxy_prune_replaced_certificates', 'dns_update_port']

// As the server gives them: it answers its default for a value never saved
const allValues = (s) => ({
  ...Object.fromEntries(TEXTS.map((k) => [k, s[k] ?? ''])),
  ...Object.fromEntries(BOOLS.map((k) => [k, Boolean(s[k])])),
  ...Object.fromEntries(Object.keys(BOUNDS).map((k) => [k, String(s[k] ?? '')])),
  proxy_acme_account_id: s.proxy_acme_account_id != null ? String(s.proxy_acme_account_id) : '',
  // Set by the environment, the port is read-only and never part of the draft
  ...(s.dns_update_port_env == null ? { dns_update_port: String(s.dns_update_port ?? 0) } : {}),
})
/** The settings one view edits: the proxy's, or the client's own. */
const valuesOf = (settings, proxy) => Object.fromEntries(Object.entries(allValues(settings)).filter(([k]) => PROXY_KEYS.includes(k) === proxy))

const sent = (k, v) => (k in BOUNDS || k === 'dns_update_port' ? Number(v) : k === 'proxy_acme_account_id' ? (v ? Number(v) : null) : v)

/**
 * The draft of the client's settings, one view at a time (`proxy`): saved in one request holding only what changed,
 * the server's bounds checked before. `props` goes to SettingsView.
 */
export function useClientSettingsForm({ settings, proxy = false, canWrite, onSaved }) {
  const { t } = useTranslation()
  const { showSuccess, showError } = useNotification()
  const { edits, setEdits, written, settle } = useEdits(settings)
  const saved = { ...valuesOf(settings, proxy), ...written }
  const draft = { ...saved, ...edits }
  const [errors, setErrors] = useState({})
  const [saving, setSaving] = useState(false)
  const [announce, setAnnounce] = useState('')
  const stateRef = useRef(null)
  const changed = Object.keys(saved).filter((k) => String(draft[k]) !== String(saved[k]))

  const validate = () => {
    const found = {}
    for (const [k, [min, max]] of Object.entries(BOUNDS)) {
      const n = Number(draft[k])
      if (k in draft && (!Number.isInteger(n) || n < min || n > max)) found[k] = t('acme.boundsError', { min, max })
    }
    if ('dns_update_port' in draft && parseDnsUpdatePort(draft.dns_update_port) === null) found.dns_update_port = t('acme.dnsUpdate.portInvalid')
    return found
  }
  const save = async () => {
    const found = validate()
    setErrors(found)
    const count = Object.keys(found).length
    if (count) {
      setAnnounce(t('scep.fixBeforeSaving', { count }))
      requestAnimationFrame(() => document.querySelector('#settings-form [aria-invalid="true"]')?.focus())
      return false
    }
    setSaving(true)
    try {
      const res = await acmeService.updateClientSettings(Object.fromEntries(changed.map((k) => [k, sent(k, draft[k])])))
      showSuccess(t('messages.success.update.settings'))
      setAnnounce(t('messages.success.update.settings'))
      settle(edits)
      await onSaved?.(res?.data || {}, changed)
      stateRef.current?.focus()
      return true
    } catch (error) {
      showError(error.message || t('messages.errors.updateFailed.settings'))
      return false
    } finally {
      setSaving(false)
    }
  }
  const change = (k, v) => {
    setEdits((e) => ({ ...e, [k]: v }))
    if (errors[k]) setErrors(({ [k]: _fixed, ...rest }) => rest)
  }
  return {
    saved, draft, errors, change,
    props: {
      values: draft, errors, changed, onChange: change, onSave: canWrite ? save : undefined,
      onReset: () => { setEdits({}); setErrors({}) }, saving, announce, stateRef,
    },
  }
}
