import { useState } from 'react'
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

