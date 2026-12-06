/**
 * Duplicate a certificate, or seed a template from it (#474): pure mappers from a certificate as
 * GET /api/v2/certificates/<id> returns it. A duplicate is a new issuance under today's rules: a new
 * key is always generated; the key, serial number, key identifiers, AIA, CDP, SCTs, SID,
 * relatedCertificate and signature algorithm are never copied. What cannot be carried over is
 * returned as notes `{ key, params }` for the form to list.
 */
import { algorithmForKeyType } from './keyAlgorithms'
import { originalDurationDays, RENEW_MAX_DAYS } from './renewalPrompt'
import { CA_KEY_USAGES, leafKeyUsages } from './keyUsages'
import { QC_SEMANTICS, QC_TYPES, VALIDATION_TYPES } from './templateExtensions'
import { SOURCE_LABEL_KEYS } from './certificateSourceLabels'

const N = 'certificates.duplicate.notes.'
const MAX_DAYS = RENEW_MAX_DAYS
// Subject attributes the issue form carries, by their RFC 4514 (or dotted) names
const SUBJECT_KEYS = {
  CN: 'cn', O: 'organization', OU: 'organizational_unit', C: 'country', ST: 'state', L: 'locality',
  E: 'email', EMAILADDRESS: 'email', '1.2.840.113549.1.9.1': 'email',
}
const SAN_TYPES = { DNS: 'dns', IP: 'ip', EMAIL: 'email', URI: 'uri', UPN: 'upn' }
const ANY_EKU = '2.5.29.37.0'
// Enrollment protocols: a duplicate of their certificate is a manual issuance, which the note says
const PROTOCOL_SOURCES = new Set(['acme', 'scep', 'est', 'wstep', 'msca'])
const MUST_STAPLE = '1.3.6.1.5.5.7.1.24'
// Per certificate by nature: never copied, never listed (the hybrid note covers relatedCertificate)
const SILENT_EXTENSIONS = new Set(['1.3.6.1.4.1.311.25.2', '1.3.6.1.5.5.7.1.36'])
// Microsoft enrollment extensions: they name an AD CS template or its policies, not this request
const MICROSOFT_EXTENSIONS = new Set(['1.3.6.1.4.1.311.20.2', '1.3.6.1.4.1.311.21.7', '1.3.6.1.4.1.311.21.10'])
// EKU OIDs each certificate type implies (backend utils/cert_profiles.py), most specific first
const TYPE_EKUS = [
  ['combined', ['1.3.6.1.5.5.7.3.1', '1.3.6.1.5.5.7.3.2']],
  ['server', ['1.3.6.1.5.5.7.3.1']], ['client', ['1.3.6.1.5.5.7.3.2']],
  ['code_signing', ['1.3.6.1.5.5.7.3.3']], ['email', ['1.3.6.1.5.5.7.3.4']],
]
const note = (key, params) => ({ key: `${N}${key}`, ...(params && { params }) })

/** Unescapes an RFC 4514 attribute value (`\,` and `\2C` forms, UTF-8 bytes). */
function unescapeValue(raw) {
  const bytes = []
  const enc = new TextEncoder()
  for (let i = 0; i < raw.length; i += 1) {
    const c = raw[i]
    if (c === '\\' && /^[0-9a-fA-F]{2}$/.test(raw.slice(i + 1, i + 3))) { bytes.push(parseInt(raw.slice(i + 1, i + 3), 16)); i += 2 }
    else if (c === '\\' && i + 1 < raw.length) { bytes.push(...enc.encode(raw[i + 1])); i += 1 }
    else bytes.push(...enc.encode(c))
  }
  return new TextDecoder().decode(new Uint8Array(bytes))
}

/** Splits *text* on *sep* outside escapes. */
function splitUnescaped(text, sep) {
  const out = []
  let cur = ''
  for (let i = 0; i < text.length; i += 1) {
    if (text[i] === '\\' && i + 1 < text.length) { cur += text[i] + text[i + 1]; i += 1 }
    else if (text[i] === sep) { out.push(cur); cur = '' }
    else cur += text[i]
  }
  out.push(cur)
  return out
}

/** `[{ type, value }]` of an RFC 4514 DN as the API stores it; a `#hex` value keeps `hex: true`. */
export function parseSubject(dn) {
  if (typeof dn !== 'string' || !dn.trim()) return []
  return splitUnescaped(dn, ',').flatMap((rdn) => splitUnescaped(rdn, '+')).map((part) => {
    const at = part.indexOf('=')
    if (at < 1) return null
    const type = part.slice(0, at).trim()
    const raw = part.slice(at + 1).trim()
    return raw.startsWith('#') ? { type, value: raw, hex: true } : { type, value: unescapeValue(raw) }
  }).filter(Boolean)
}

/** The issue form's subject fields of *dn*, and a note per attribute left out. */
function subjectOf(dn) {
  const fields = {}
  const notes = []
  // pyca writes the most significant RDN last: read in issuance order, the first value of a type wins
  for (const { type, value, hex } of parseSubject(dn).reverse()) {
    const key = SUBJECT_KEYS[type.toUpperCase()] || SUBJECT_KEYS[type]
    if (!key || hex) notes.push(note('subjectAttribute', { type }))
    else if (fields[key] !== undefined) notes.push(note('subjectRepeated', { type }))
    else fields[key] = value
  }
  if (!fields.cn) notes.push(note('noCommonName'))
  return { fields, notes }
}

const extensionsOf = (cert) => (cert?.extensions && typeof cert.extensions === 'object' ? cert.extensions : {})

/** True for a CA certificate (BasicConstraints cA): neither duplicated nor made a template. */
export const isCaCertificate = (cert) => extensionsOf(cert).basic_constraints?.ca === true

/** The registry row of the certificate's key, or null. */
const keyRow = (cert) => algorithmForKeyType(cert?.key_type)
  || algorithmForKeyType([cert?.key_algorithm, cert?.key_size].filter(Boolean).join(' '))

/** `{ days, note }`: the original duration, bounded to what an issuance accepts. */
function validityOf(cert) {
  const days = originalDurationDays(cert)
  if (!days) return { days: null }
  if (days > MAX_DAYS) return { days: MAX_DAYS, note: note('validity', { days, max: MAX_DAYS }) }
  return { days: Math.max(1, days) }
}

const ekuOids = (cert) => (extensionsOf(cert).extended_key_usage?.usages || []).map((u) => u?.oid).filter(Boolean)

/** The certificate type whose EKUs are all in *oids* (the stored one first), else custom. */
function certTypeFor(oids, stored) {
  const fits = ([, need]) => need.every((oid) => oids.includes(oid))
  const own = TYPE_EKUS.find(([type]) => type === stored)
  if (own && fits(own)) return own
  return TYPE_EKUS.find(fits) || ['custom', []]
}

/**
 * The issue form's prefill for a duplicate of *cert*: `{ initialData, notes }`. The CA (`ca_ref`)
 * and the template (`template_id`) are resolved by the form once its lists are loaded.
 */
export function duplicateCertificate(cert) {
  const notes = []
  const ext = extensionsOf(cert)
  const { fields: subject, notes: subjectNotes } = subjectOf(cert?.subject)
  notes.push(...subjectNotes)

  const entries = ext.subject_alt_names?.entries
  const sans = []
  for (const { type, value } of Array.isArray(entries) ? entries : []) {
    const formType = SAN_TYPES[String(type).toUpperCase()]
    if (formType && typeof value === 'string') sans.push({ type: formType, value })
    else notes.push(note('sanType', { type, value }))
  }

  const row = keyRow(cert)
  let key = {}
  if (row?.issue) key = { key_type: row.issue[0], key_size: row.issue[1] }
  else notes.push(note('key', { key: cert?.key_type || cert?.key_algorithm || '' }))

  const validity = validityOf(cert)
  if (validity.note) notes.push(validity.note)

  const usages = ext.key_usage?.usages || []
  const caBits = usages.filter((u) => CA_KEY_USAGES.includes(u))
  if (caBits.length) notes.push(note('caKeyUsage', { list: caBits.join(', ') }))

  const oids = ekuOids(cert)
  if (oids.includes(ANY_EKU)) notes.push(note('anyEku'))
  const kept = oids.filter((oid) => oid !== ANY_EKU)
  const [certType, implied] = certTypeFor(kept, String(cert?.cert_type || '').replace(/_cert$/, ''))

  const others = Array.isArray(ext.other_extensions) ? ext.other_extensions : []
  const customExt = []
  const dropped = []
  for (const x of others) {
    if (!x?.oid || x.oid === MUST_STAPLE || SILENT_EXTENSIONS.has(x.oid)) continue
    if (x.reserved || MICROSOFT_EXTENSIONS.has(x.oid) || !x.value_hex) dropped.push(x.name || x.oid)
    else customExt.push({ oid: x.oid, critical: x.critical === true, value: x.value_hex })
  }
  if (ext.qc_statements) dropped.push('qcStatements')
  if ((ext.certificate_policies?.policies || []).length) dropped.push('certificatePolicies')
  if (dropped.length) notes.push(note('extensions', { list: dropped.join(', ') }))

  if (cert?.hybrid_role || cert?.related_certificate_id) notes.push(note('hybrid'))
  // `labels`: params the form translates itself (i18n keys), here the source's label
  if (PROTOCOL_SOURCES.has(cert?.source)) {
    notes.push({ ...note('protocol'), labels: { source: `certificates.${SOURCE_LABEL_KEYS[cert.source]}` } })
  }

  return {
    initialData: {
      ...subject,
      cn: subject.cn || '',
      ...key,
      sans,
      ...(validity.days && { validity_days: validity.days }),
      cert_type: certType,
      extra_ekus: kept.filter((oid) => !implied.includes(oid)),
      key_usage: leafKeyUsages(usages),
      ocsp_must_staple: cert?.ocsp_must_staple === true || others.some((x) => x?.oid === MUST_STAPLE),
      customExt,
      duplicate: {
        id: cert?.id ?? null,
        name: cert?.cn || cert?.common_name || '',
        ca_ref: cert?.caref || null,
        ca_name: cert?.issuer_name || '',
        template_id: cert?.template_id ?? null,
        key: row?.issue ? row.label : null,
        notes,
      },
    },
    notes,
  }
}

/** `{ caId, note }`: the duplicate's CA among the *signers* the operator may issue from, else none. */
export function resolveDuplicateCa(duplicate, signers) {
  const ca = duplicate?.ca_ref ? (signers || []).find((c) => c.refid === duplicate.ca_ref) : null
  if (ca) return { caId: String(ca.id) }
  return { caId: '', note: note('ca', { name: duplicate?.ca_name || duplicate?.ca_ref || '' }) }
}

/** `{ template, note }`: the duplicate's template when it is offered and active, else none. */
export function resolveDuplicateTemplate(duplicate, templates) {
  if (duplicate?.template_id == null) return { template: null }
  const tpl = (templates || []).find((x) => String(x.id) === String(duplicate.template_id))
  if (tpl && tpl.is_active !== false) return { template: tpl }
  return { template: null, note: note('template') }
}

// ── Template from a certificate ─────────────────────────────────────────────

const T = 'templates.fromCertificate.notes.'
const tnote = (key, params) => ({ key: `${T}${key}`, ...(params && { params }) })
const TEMPLATE_DN = [['O', 'organization'], ['OU', 'organizational_unit'], ['C', 'country'], ['ST', 'state'], ['L', 'locality']]
// The template editor's key usage names (backend templates accept contentCommitment)
const TEMPLATE_KU = { digitalSignature: 'digitalSignature', nonRepudiation: 'contentCommitment', keyEncipherment: 'keyEncipherment',
  dataEncipherment: 'dataEncipherment', keyAgreement: 'keyAgreement' }
const EKU = { server: '1.3.6.1.5.5.7.3.1', client: '1.3.6.1.5.5.7.3.2', code: '1.3.6.1.5.5.7.3.3', email: '1.3.6.1.5.5.7.3.4',
  ocsp: '1.3.6.1.5.5.7.3.9', ipsecEnd: '1.3.6.1.5.5.7.3.5', ipsecUser: '1.3.6.1.5.5.7.3.7', smartcard: '1.3.6.1.4.1.311.20.2.2' }
const ANY_POLICY = '2.5.29.32.0'
const RESERVED_POLICY_OIDS = new Set(VALIDATION_TYPES.map((v) => v.oid))
const QC_FIELDS = ['compliance', 'sscd', 'type', 'cc_legislation', 'pds', 'retention_period', 'limit_value', 'semantics']

/** A template type (backend templates.py) read from the EKUs; custom when none fits. */
export function templateTypeFor(oids) {
  const has = (...list) => list.every((o) => oids.includes(o))
  const only = (...list) => has(...list) && oids.length === list.length
  if (has(EKU.smartcard)) return 'smartcard_logon'
  if (only(EKU.ocsp)) return 'ocsp_signing'
  if (only(EKU.code)) return 'code_signing'
  if (only(EKU.email)) return 'email'
  if (only(EKU.server, EKU.ipsecEnd)) return 'vpn_server'
  if (only(EKU.client, EKU.ipsecUser)) return 'vpn_client'
  if (only(EKU.server)) return 'web_server'
  if (only(EKU.client)) return 'client_auth'
  return 'custom'
}

/** *base*, else "*base* (2)", "(3)"... : a name none of *taken* has (names are unique). */
export function uniqueTemplateName(base, taken) {
  const names = new Set((taken || []).map((n) => String(n).toLowerCase()))
  if (!names.has(base.toLowerCase())) return base
  for (let i = 2; ; i += 1) if (!names.has(`${base} (${i})`.toLowerCase())) return `${base} (${i})`
}

/**
 * A template (no id) seeded from *cert* for the template editor, `{ seed, notes, sanTypes }`.
 * The subject keeps O, OU, C, ST and L only: the common name and email belong to each request.
 */
export function templateSeedFromCertificate(cert, { name, nameFor, fallbackCn = 'Certificate', takenNames = [] } = {}) {
  const notes = []
  const ext = extensionsOf(cert)
  const { fields } = subjectOf(cert?.subject)
  const dn = Object.fromEntries(TEMPLATE_DN.filter(([, key]) => fields[key]).map(([short, key]) => [short, fields[key]]))

  const usages = ext.key_usage?.usages || []
  const leftOut = usages.filter((u) => !TEMPLATE_KU[u])
  if (leftOut.length) notes.push(tnote('keyUsage', { list: leftOut.join(', ') }))
  const keyUsage = leafKeyUsages(usages).map((u) => TEMPLATE_KU[u]).filter(Boolean)

  const ekus = (ext.extended_key_usage?.usages || []).filter((u) => u?.oid && u.oid !== ANY_EKU)
  // The editor ticks EKUs by their name; one the server cannot name stays as its OID
  const ekuNames = ekus.map((u) => (u.name && u.name !== u.oid ? u.name : u.oid))

  const row = keyRow(cert)
  const keyType = row?.generate ? row.label : ''
  if (!keyType) notes.push(tnote('keyType', { key: cert?.key_type || cert?.key_algorithm || '' }))

  const entries = ext.subject_alt_names?.entries || []
  const sanTypes = [...new Set(entries.map((e) => SAN_TYPES[String(e?.type).toUpperCase()]).filter(Boolean))]

  // A reserved CA/B Forum OID is the validation type, kept first even when the CA hung its CPS on it;
  // other policies with qualifiers are the CA's CPS, which the CA adds itself
  const allPolicies = (ext.certificate_policies?.policies || []).filter((p) => p?.oid)
  const reserved = [...new Set(allPolicies.filter((p) => RESERVED_POLICY_OIDS.has(p.oid)).map((p) => p.oid))]
  // Two types are kept for the editor, which shows the conflict to resolve
  if (reserved.length > 1) notes.push(tnote('validationTypes', { list: reserved.join(', ') }))
  let rest = allPolicies.filter((p) => !RESERVED_POLICY_OIDS.has(p.oid))
  // A template refuses anyPolicy beside a reserved OID, qualified or not: the CA moves its CPS onto that OID
  if (reserved.length && rest.some((p) => p.oid === ANY_POLICY)) {
    rest = rest.filter((p) => p.oid !== ANY_POLICY)
    notes.push(tnote('anyPolicy'))
  }
  const unqualified = rest.filter((p) => !(p.qualifiers || []).length).map((p) => p.oid)
  const policies = [...reserved, ...unqualified]
  const qualified = rest.filter((p) => (p.qualifiers || []).length).map((p) => p.oid)
  if (qualified.length) notes.push(tnote('qualifiedPolicies', { list: qualified.join(', ') }))

  let qc = null
  if (ext.qc_statements) {
    qc = Object.fromEntries(QC_FIELDS.filter((f) => ext.qc_statements[f] !== undefined).map((f) => [f, ext.qc_statements[f]]))
    // One type and one semantics of the editor's lists: anything else is said, not guessed
    if (qc.type !== undefined && !QC_TYPES.includes(qc.type)) { delete qc.type; notes.push(tnote('qcTypes')) }
    if (qc.semantics !== undefined && !QC_SEMANTICS.includes(qc.semantics)) { delete qc.semantics; notes.push(tnote('qcTypes')) }
    if (ext.qc_statements.other?.length) notes.push(tnote('qcOther', { list: ext.qc_statements.other.join(', ') }))
  }

  const customExtensions = []
  const dropped = []
  for (const x of Array.isArray(ext.other_extensions) ? ext.other_extensions : []) {
    if (!x?.oid || SILENT_EXTENSIONS.has(x.oid)) continue
    if (x.reserved || MICROSOFT_EXTENSIONS.has(x.oid) || !x.value_hex) dropped.push(x.name || x.oid)
    else customExtensions.push({ oid: x.oid, critical: x.critical === true, value: x.value_hex })
  }
  if (dropped.length) notes.push(note('extensions', { list: dropped.join(', ') }))

  const validity = validityOf(cert)
  const firstDns = entries.find((e) => String(e?.type).toUpperCase() === 'DNS' && typeof e.value === 'string')?.value
  const cn = fields.cn || cert?.cn || cert?.common_name || firstDns || fallbackCn
  const base = name || (nameFor ? nameFor(cn) : `${cn} template`)
  const seed = {
    name: uniqueTemplateName(base, takenNames),
    description: '',
    template_type: templateTypeFor(ekus.map((u) => u.oid)),
    key_type: keyType,
    ...(validity.days && { validity_days: validity.days }),
    dn_template: dn,
    extensions_template: {
      key_usage: keyUsage,
      extended_key_usage: ekuNames,
      san_types: sanTypes,
      ...(qc && Object.keys(qc).length && { qc_statements: qc }),
      ...(policies.length && { certificate_policies: policies }),
    },
    enforce_san_types: true,
    custom_extensions: customExtensions,
  }
  return { seed, notes, sanTypes }
}
