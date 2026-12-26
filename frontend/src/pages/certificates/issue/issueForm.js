/** The lists, the defaults and the pure rules of the issue form. */
import { daysDuration, durationFromStored } from '../../../lib/duration'
import { issueKeyLabel } from '../../../lib/policyAlgorithms'
import { leafKeyUsages } from '../../../lib/keyUsages'
import { rowsFromStored } from '../../../lib/customExtensions'
import { VALIDITY } from '../../../constants/config'
import { DRAFT_FIELDS } from './issueDrafts'

export const P = 'certificates.issueForm.'
export const DEFAULT_DAYS = VALIDITY.DEFAULT_DAYS
export const SAN_TYPES = ['dns', 'ip', 'email', 'uri', 'upn']
export const SAN_LABEL = { dns: 'DNS', ip: 'IP', email: 'Email', uri: 'URI', upn: 'UPN' }
// Review rows read as a DN or a sentence: under their term in a narrow dialog
export const LONG_ROWS = new Set(['subject', 'description', 'extensions'])
export const SAN_PLACEHOLDER = { dns: 'service.example.com', ip: '192.0.2.10', email: 'alice@example.com', uri: 'https://service.example.com', upn: 'alice@example.com' }
export const COMMON_EKUS = [
  ['serverAuth', '1.3.6.1.5.5.7.3.1'], ['clientAuth', '1.3.6.1.5.5.7.3.2'], ['codeSigning', '1.3.6.1.5.5.7.3.3'],
  ['emailProtection', '1.3.6.1.5.5.7.3.4'], ['timeStamping', '1.3.6.1.5.5.7.3.8'],
]
export const EKU_NAME = Object.fromEntries(COMMON_EKUS.map(([name, oid]) => [oid, name]))
// EKU OIDs a cert_type implies (mirror of backend cert_profiles)
export const EKU_DEFAULTS_BY_TYPE = {
  server: ['1.3.6.1.5.5.7.3.1'], client: ['1.3.6.1.5.5.7.3.2'], combined: ['1.3.6.1.5.5.7.3.1', '1.3.6.1.5.5.7.3.2'],
  code_signing: ['1.3.6.1.5.5.7.3.3'], email: ['1.3.6.1.5.5.7.3.4'], custom: [],
}
export const OID_RE = /^[0-2](?:\.(?:0|[1-9]\d*)){1,15}$/
export const ANY_EKU = '2.5.29.37.0'
// TLS Feature (RFC 7633): shown as OCSP Must-Staple
export const MUST_STAPLE_OID = '1.3.6.1.5.5.7.1.24'
export const SUBJECT_KEYS = ['country', 'state', 'locality', 'organization', 'organizational_unit', 'email']
export const SUBJECT_FIELDS = [['country', 'country', 2], ['state', 'state'], ['locality', 'locality'],
  ['organization', 'organization'], ['organizational_unit', 'orgUnit'], ['email', null]]
const DN_KEYS = [['O', 'organization'], ['OU', 'organizational_unit'], ['C', 'country'], ['ST', 'state'], ['L', 'locality']]
// Template types -> cert_type; unmapped ones are custom (the template's own KU/EKU govern)
const TYPE_MAP = {
  web_server: 'server', vpn_server: 'server', client_auth: 'client', vpn_client: 'client', piv: 'client',
  email: 'email', code_signing: 'code_signing',
}
// Extensions UCM sets itself: the server refuses them as custom ones (RFC 5280 §4.2, one instance each)
export const UCM_EXTENSIONS = {
  '2.5.29.15': 'Key Usage', '2.5.29.17': 'Subject Alternative Name', '2.5.29.19': 'Basic Constraints',
  '2.5.29.31': 'CRL Distribution Points', '2.5.29.37': 'Extended Key Usage', '1.3.6.1.5.5.7.1.1': 'Authority Information Access',
}
// Options of a list that show more of it instead of choosing
export const SHOW_PINS = '__pins__'
export const SHOW_HIDDEN = '__hidden__'
// Entries that are UI toggles or server-driven values: a draft is kept only when an entry changed
const SNAPSHOT_SKIP = new Set(['advanced', 'showAllTemplates', 'showHiddenCas', 'keyBy', 'daysBy'])

// The duration a template gives: its exact seconds when it is shorter than a day or between whole days (#477)
export const templateDuration = (tpl) => durationFromStored(tpl?.validity_days || DEFAULT_DAYS, tpl?.validity_seconds)

/** A prefilled duration (a duplicate's): its seconds under a day, else its days; null without one. */
function prefilledDuration(initialData) {
  const seconds = initialData?.validity_seconds
  if (Number.isInteger(seconds) && seconds > 0) return durationFromStored(null, seconds)
  return Number.isInteger(initialData?.validity_days) ? daysDuration(initialData.validity_days) : null
}

/** The issue form's type of a template; a server without one. */
export const templateType = (tpl) => (tpl ? TYPE_MAP[tpl.template_type] || 'custom' : 'server')

/** The entries of a form just opened, prefilled by a duplicate or a file. */
export function freshDraft(initialData) {
  const prefillKey = initialData?.key_type ? issueKeyLabel(initialData.key_type, initialData.key_size) : null
  const subject = Object.fromEntries(SUBJECT_KEYS.map((k) => [k, initialData?.[k] || '']))
  // A prefilled duration is the user's: choosing a CA or a template does not replace it
  const prefilled = prefilledDuration(initialData)
  const sans = initialData?.sans?.filter((s) => s && typeof s.type === 'string' && typeof s.value === 'string')
    .map((s) => ({ type: String(s.type).toLowerCase(), value: s.value }))
  const extraEkus = Array.isArray(initialData?.extra_ekus) ? initialData.extra_ekus.filter((o) => typeof o === 'string') : []
  return {
    template: '', ca_id: initialData?.ca_id != null ? String(initialData.ca_id) : '', cn: initialData?.cn || '',
    description: '', keySource: 'generate', csr: '',
    key: prefillKey || '', keyBy: prefillKey ? 'user' : null,
    // validity_days is the amount typed, in validity_unit (#477)
    validityMode: 'days',
    validity_days: prefilled ? prefilled.amount : String(DEFAULT_DAYS),
    validity_unit: prefilled?.unit || 'days',
    daysBy: prefilled ? 'user' : null, expiry_date: '',
    // Without expiry (#497): null follows the template, a boolean is the operator's
    no_expiry: initialData?.no_expiry === true ? true : null,
    sans: sans?.length ? sans : [{ type: 'dns', value: '' }],
    advanced: !!initialData?.duplicate, cert_type: initialData?.cert_type in EKU_DEFAULTS_BY_TYPE ? initialData.cert_type : 'server',
    extra_ekus: extraEkus, ocsp_must_staple: initialData?.ocsp_must_staple === true, key_usage: leafKeyUsages(initialData?.key_usage),
    subject, customExt: rowsFromStored(initialData?.customExt), hybrid: false, hybrid_classical: '', hybrid_pq: '',
    showAllTemplates: false, showHiddenCas: false,
  }
}

// Numbers in the interface language ("3 650" in French)
export const num = (n) => Number(n).toLocaleString((typeof document !== 'undefined' && document.documentElement.lang) || undefined)

export const snapshot = (d) => JSON.stringify(DRAFT_FIELDS.filter((k) => !SNAPSHOT_SKIP.has(k) && !(k === 'key' && !d.keyBy))
  .map((k) => d[k]))

const dnOf = (tpl) => {
  if (!tpl) return {}
  if (typeof tpl.dn_template !== 'string') return tpl.dn_template || {}
  try { return JSON.parse(tpl.dn_template || '{}') } catch { return {} }
}

/** The subject fields a template's DN sets ("{email}" placeholders of the built-in templates are no address). */
export function templateSubject(tpl) {
  const dn = dnOf(tpl)
  const out = {}
  for (const [field, key] of DN_KEYS) if (dn[field]) out[key] = dn[field]
  if (dn.emailAddress && !/[{}]/.test(dn.emailAddress)) out.email = dn.emailAddress.trim()
  return out
}

/** A template's extensions, an object or its JSON. */
export function extOf(tpl) {
  let value = tpl?.extensions_template
  if (typeof value === 'string') { try { value = JSON.parse(value) } catch { value = null } }
  return value || {}
}
