import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNotification } from '../../../contexts'
import { ACME_CLIENT_LABELS } from '../../../lib/keyAlgorithms'
import { acmeService } from '../../../services'
import { keepNewer } from '../../../hooks/useSaveParts'
import { parseDnsUpdatePort } from '../dnsUpdatePort'

// Bounds of the integer settings, as the server checks them
const BOUNDS = { renewal_days: [1, 60, 30], dns_propagation_timeout: [0, 3600, 120], dns_propagation_delay: [0, 300, 10], tls_alpn_port: [1, 65535, 443] }
const BOOLS = { renewal_enabled: true, verify_ssl: true, debug_logging: false, allow_loopback_upstream: false, proxy_verify_ssl: true, proxy_prune_replaced_certificates: false }
const TEXTS = { environment: 'staging', email: '', dns01_resolver_mode: 'auto', dns01_nameservers: '', key_type: ACME_CLIENT_LABELS[0], account_key_type: 'ES256' }
const PROXY_KEYS = ['proxy_acme_account_id', 'proxy_verify_ssl', 'proxy_prune_replaced_certificates', 'dns_update_port']

const allValues = (s) => ({
  ...Object.fromEntries(Object.entries(TEXTS).map(([k, d]) => [k, s[k] || d])),
  ...Object.fromEntries(Object.entries(BOOLS).map(([k, d]) => [k, s[k] ?? d])),
  ...Object.fromEntries(Object.entries(BOUNDS).map(([k, [, , d]]) => [k, String(s[k] ?? d)])),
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
  const saved = valuesOf(settings, proxy)
  const [edits, setEdits] = useState({})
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
      if (await onSaved?.(res?.data || {}, changed) !== false) setEdits((now) => keepNewer(now, edits))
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
    draft, errors, change,
    props: {
      values: draft, errors, changed, onChange: change, onSave: canWrite ? save : undefined,
      onReset: () => { setEdits({}); setErrors({}) }, saving, announce, stateRef,
    },
  }
}
