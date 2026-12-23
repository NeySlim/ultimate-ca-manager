/**
 * Duplicate a certificate, or seed a template from it (#474): pure mappers from a certificate as
 * GET /api/v2/certificates/<id> returns it. A duplicate is a new issuance under today's rules: a new
 * key is always generated; the key, serial number, key identifiers, AIA, CDP, SCTs, SID,
 * relatedCertificate and signature algorithm are never copied. What cannot be carried over is
 * returned as notes `{ key, params }` for the form to list. A file read by POST .../prefill has the
 * same shape (#474): its `{ file: { name, count } }` names it and says when only its first certificate counts.
 */
import { algorithmForKeyType, parentDigestFor, strongerDigest } from './keyAlgorithms'
import { originalDurationDays, originalDurationSeconds, RENEW_MAX_DAYS } from './renewalPrompt'
import { CA_KEY_USAGES, leafKeyUsages } from './keyUsages'
import { QC_SEMANTICS, QC_TYPES, VALIDATION_TYPES } from './templateExtensions'
import { SOURCE_LABEL_KEYS } from './certificateSourceLabels'
import { signingCas } from './caSelection'
import { serverMs } from './serverTime'
import { isNoExpiry } from './expiry'
import { COMPLIANCE_PROFILE_NAMES } from './complianceProfiles'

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
// A file of several certificates is read for its first one only, which the notice says
const fileNotes = (file) => (file?.count > 1 ? [note('firstOfMany', { count: file.count - 1 })] : [])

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

/** True for a CA certificate (BasicConstraints cA): neither duplicated nor made a template from the certificate. */
export const isCaCertificate = (cert) => extensionsOf(cert).basic_constraints?.ca === true

/** The registry row of the certificate's key, or null. */
const keyRow = (cert) => algorithmForKeyType(cert?.key_type)
  || algorithmForKeyType([cert?.key_algorithm, cert?.key_size].filter(Boolean).join(' '))

/**
 * `{ days, seconds, note }`: the original duration, bounded to what an issuance accepts (#477): its
 * seconds when not whole days under 7 days; from 7 days up the whole days, the hours left rounded down.
 */
function validityOf(cert) {
  if (isNoExpiry(cert?.valid_to)) return { days: null, noExpiry: true }
  const days = originalDurationDays(cert)
  const seconds = originalDurationSeconds(cert)
  if (seconds && seconds % 86400 !== 0 && seconds < 7 * 86400) return { days: null, seconds }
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
export function duplicateCertificate(cert, { file = null } = {}) {
  const notes = fileNotes(file)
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
      ...(validity.seconds && { validity_seconds: validity.seconds }),
      ...(validity.noExpiry && { no_expiry: true }),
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
        ...(file && { file: file.name }),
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
  // A file names its issuer by its AKI only: no CA the operator may use holds that key
  return { caId: '', note: note(duplicate?.file ? 'caFromFile' : 'ca', { name: duplicate?.ca_name || duplicate?.ca_ref || '' }) }
}

/** `{ template, note }`: the duplicate's template when it is offered and active, else none. */
export function resolveDuplicateTemplate(duplicate, templates) {
  if (duplicate?.template_id == null) return { template: null }
  const tpl = (templates || []).find((x) => String(x.id) === String(duplicate.template_id))
  if (tpl && tpl.is_active !== false) return { template: tpl }
  return { template: null, note: note('template') }
}

// ── Duplicate of a CA ───────────────────────────────────────────────────────

const C = 'cas.duplicate.notes.'
const canote = (key, params) => ({ key: `${C}${key}`, ...(params && { params }) })
// What the creation form offers (CreateCAModal), and the API ceiling of a CA's duration
const CA_FORM_KU = ['digitalSignature', 'keyCertSign', 'cRLSign']
const CA_FORM_NC = new Set(['dns', 'ip', 'email'])
const CA_VALIDITY_YEARS = [1, 2, 3, 5, 10, 15, 20]
const SERVER_AUTH = '1.3.6.1.5.5.7.3.1'
// What create_ca takes in an intermediate's EKU (utils/eku_validation.py)
const EKU_OID = /^[0-2](?:\.(?:0|[1-9]\d*)){1,15}$/
const MAX_EKUS = 16
// The certificate extension each policy setting of a CA rebuilds (RFC 5280 §4.2.1.11, §4.2.1.14, §4.2.2.2)
const SETTING_EXTENSIONS = {
  inhibitAnyPolicy: '2.5.29.54', policyConstraintsRequire: '2.5.29.36', policyConstraintsInhibit: '2.5.29.36',
  siaUrls: '1.3.6.1.5.5.7.1.11',
}
const CA_SUBJECT = ['organization', 'organizational_unit', 'country', 'state', 'locality']

// What create_ca takes in a name constraint (api/v2/cas/crud.py _normalize_name_constraints)
// create_ca's ceiling per list (crud.py _MAX_NAME_CONSTRAINTS): beyond it the whole request is refused
const MAX_NAME_CONSTRAINTS = 32
const LDH = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$/
const MAILBOX = /^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*$/
const ncPasses = (r) => {
  const v = r?.value
  if (!CA_FORM_NC.has(r?.type) || typeof v !== 'string' || !v || v.length > 255 || !/^[\x20-\x7e]+$/.test(v)) return false
  if (r.type === 'ip') return /^[0-9A-Fa-f:.]+\/\d{1,3}$/.test(v)
  if (r.type === 'dns') return LDH.test(v)
  const at = v.indexOf('@')
  if (at >= 0) return v.indexOf('@', at + 1) < 0 && at <= 64 && MAILBOX.test(v.slice(0, at)) && LDH.test(v.slice(at + 1))
  return LDH.test(v.startsWith('.') ? v.slice(1) : v)
}

/** 'sha384' out of 'SHA-384', 'sha384WithRSAEncryption' or 'RSASSA-PSS (SHA-384)'; null for none. */
const hashOf = (name) => {
  const m = /SHA-?(256|384|512)/i.exec(String(name || ''))
  return m ? `sha${m[1]}` : null
}

/**
 * *hash*, or 'auto' when the server's own choice gives it (ca_creation._default_ca_digest): the
 * stronger of the key's and the parent key's digests, the parent's alone for a key that takes none.
 */
function autoUnless(hash, keyDigest, parentKeyType) {
  if (!hash) return 'auto'
  const parentDigest = parentDigestFor(parentKeyType)
  // A key that takes none under a parent whose key is unknown (a picker row) or takes none: no digest to pin
  if (keyDigest === null && !parentDigest) return 'auto'
  const auto = keyDigest === null ? parentDigest
    : keyDigest ? strongerDigest(keyDigest, parentDigest) : keyDigest
  return hash === auto ? 'auto' : hash
}

/**
 * The digest of a duplicate's form once its parent (key type *parentKeyType*) is known, for the
 * form's key of digest *keyDigest* (the source's by default).
 */
export function resolveDuplicateDigest(initialData, parentKeyType, keyDigest = initialData?.duplicate?.key_digest) {
  const d = initialData?.duplicate
  return d ? autoUnless(d.hash, keyDigest, parentKeyType) : 'auto'
}

/** `{ noExpiry }` for a CA without expiry (#497), `{ years }` when a preset of the form, else `{ days }`. */
function caValidityOf(ca) {
  if (isNoExpiry(ca?.valid_to)) return { validity: { noExpiry: true } }
  const days = originalDurationDays(ca)
  if (!days) return { validity: null }
  if (CA_VALIDITY_YEARS.includes(days / 365)) return { validity: { years: days / 365 } }
  return { validity: { days } }
}

/**
 * The creation form's prefill for a duplicate of *ca* (GET /api/v2/cas/<id>): `{ initialData, notes }`.
 * The common name is never carried: two CAs named alike are allowed (RFC 5280) but mislead chain building.
 * A new key is always generated; the serial number, key identifiers, signature and dates are never copied.
 * The parent and the HSM provider are resolved by the form once its lists are loaded.
 */
export function duplicateCA(ca, { file = null } = {}) {
  const notes = fileNotes(file)
  const ext = extensionsOf(ca)
  const { fields, notes: subjectNotes } = subjectOf(ca?.subject)
  notes.push(...subjectNotes.filter((n) => n.key !== `${N}noCommonName`))
  if (fields.email) notes.push(canote('email', { value: fields.email }))
  const subject = { cn: '', ...Object.fromEntries(CA_SUBJECT.map((k) => [k, fields[k] || ''])) }

  const external = ca?.imported_from === 'external_csr'
  const type = external ? 'external' : (ca?.is_root === true || ca?.type === 'root') ? 'root' : 'intermediate'

  const row = keyRow(ca)
  const key = row?.ca ? { keyAlgo: row.ca[0], keySize: row.ca[1] } : null
  if (!key) notes.push(canote('key', { key: ca?.key_type || ca?.key_algorithm || '' }))
  const hsm = ca?.uses_hsm
    ? { provider_id: ca.hsm_provider_id ?? null, provider_name: ca.hsm_provider_name || '', algorithm: row?.label || null }
    : null

  const { validity, note: validityNote } = caValidityOf(ca)
  if (validityNote && type !== 'external') notes.push(validityNote)

  const hash = hashOf(ca?.hash_algorithm) || hashOf(ca?.signature_algorithm)
  const sha3 = [ca?.hash_algorithm, ca?.signature_algorithm].find((n) => /SHA-?3/i.test(String(n || '')))
  if (!hash && sha3) notes.push(canote('digest', { name: ca.hash_algorithm || sha3 }))

  // A file carries no compliance profile: the form's default applies (null), not « none »
  const profile = ca?.compliance_profile || ''
  const complianceProfile = file ? null : !profile || COMPLIANCE_PROFILE_NAMES.includes(profile) ? profile : null
  if (complianceProfile === null && !file) notes.push(canote('profile', { name: profile }))

  const usages = ext.key_usage?.usages
  const keyUsage = Array.isArray(usages) ? CA_FORM_KU.filter((u) => usages.includes(u)) : null
  const otherKu = (usages || []).filter((u) => !CA_FORM_KU.includes(u))
  if (otherKu.length) notes.push(canote('keyUsage', { list: otherKu.join(', ') }))

  // An intermediate's EKU goes whole (serverAuth by its box, the rest as they are): narrowing it
  // to serverAuth would void the clientAuth leaves under it. A root takes none (the API refuses it)
  const ekus = (ext.extended_key_usage?.usages || []).filter((u) => u?.oid)
  const ekuList = ekus.map((u) => u.oid)
  const refusedEku = ekuList.filter((oid) => oid === ANY_EKU || oid.length > 64 || !EKU_OID.test(oid))
  let ekuServerAuth = false
  let ekuKept = []
  if (type !== 'intermediate') {
    if (ekus.length) notes.push(canote('eku', { list: ekus.map((u) => u.name || u.oid).join(', ') }))
  } else if (ekuList.length > MAX_EKUS) {
    notes.push(canote('ekuTooMany', { count: ekuList.length, max: MAX_EKUS }))
  } else if (refusedEku.length) {
    notes.push(canote('ekuRefused', { list: ekuList.join(', '), refused: refusedEku.join(', ') }))
  } else {
    ekuServerAuth = ekuList.includes(SERVER_AUTH)
    ekuKept = ekuList.filter((oid) => oid !== SERVER_AUTH)
  }

  // *which* names the list in the note: an excluded subtree left out widens what the new CA may issue
  const constraints = (list, which) => {
    const rows = []
    for (const r of Array.isArray(list) ? list : []) {
      if (ncPasses(r)) rows.push({ type: r.type, value: r.value })
      else notes.push(canote(`nameConstraint${which}`, { type: r?.type, value: r?.value }))
    }
    const extra = rows.splice(MAX_NAME_CONSTRAINTS)
    if (extra.length) {
      notes.push(canote(`nameConstraintsTooMany${which}`, { list: extra.map((r) => `${r.type}: ${r.value}`).join(', '), max: MAX_NAME_CONSTRAINTS }))
    }
    return rows
  }
  // A CA created here has its constraints in columns; an imported CA only in its certificate
  const columns = [ca?.name_constraints_permitted, ca?.name_constraints_excluded].some((l) => Array.isArray(l) && l.length)
  const ncPermitted = constraints(columns ? ca?.name_constraints_permitted : ext.name_constraints?.permitted_names, 'Permitted')
  const ncExcluded = constraints(columns ? ca?.name_constraints_excluded : ext.name_constraints?.excluded_names, 'Excluded')
  const pathLength = ca?.path_length ?? ext.basic_constraints?.path_length

  // Policy settings the API takes at creation without a field in the form: sent as they are
  const policy = {}
  if (ca?.inhibit_any_policy != null) policy.inhibitAnyPolicy = ca.inhibit_any_policy
  if (ca?.policy_constraints_require != null) policy.policyConstraintsRequire = ca.policy_constraints_require
  if (ca?.policy_constraints_inhibit != null) policy.policyConstraintsInhibit = ca.policy_constraints_inhibit
  if (ca?.sia_enabled && Array.isArray(ca.sia_urls) && ca.sia_urls.length) policy.siaUrls = [...ca.sia_urls]
  const carried = external ? {} : policy
  if (external && Object.keys(policy).length) notes.push(canote('policies', { list: Object.keys(policy).join(', ') }))

  // Settings of the CA's details that the creation does not take: set again on the new CA
  if (ca?.cdp_enabled) notes.push(canote('cdp', { url: ca.cdp_url || '' }))
  if (ca?.ocsp_enabled) notes.push(canote('ocsp', { url: ca.ocsp_url || '' }))
  if (ca?.aia_ca_issuers_enabled) notes.push(canote('aia', { url: ca.aia_ca_issuers_url || '' }))
  if (ca?.cps_enabled) notes.push(canote('cps', { oid: ca.cps_oid || '', uri: ca.cps_uri || '' }))
  if (ca?.enforce_unique_subject) notes.push(canote('uniqueSubject'))
  if (ca?.issuance_hidden) notes.push(canote('issuanceHidden'))

  // An intermediate's policies are its parent's, set again when it signs; a root's own are not reproduced.
  // An extension a policy setting rebuilds (or the external signer sets, said above) is no loss
  const rebuilt = new Set(Object.keys(policy).map((k) => SETTING_EXTENSIONS[k]))
  const dropped = (Array.isArray(ext.other_extensions) ? ext.other_extensions : [])
    .filter((x) => x?.oid && !SILENT_EXTENSIONS.has(x.oid) && !rebuilt.has(x.oid)).map((x) => x.name || x.oid)
  if (type !== 'intermediate' && (ext.certificate_policies?.policies || []).length) dropped.push('certificatePolicies')
  if (dropped.length) notes.push(note('extensions', { list: dropped.join(', ') }))

  const issuerCn = parseSubject(ca?.issuer).reverse().find((a) => a.type.toUpperCase() === 'CN' && !a.hex)?.value
  return {
    initialData: {
      type,
      subject,
      // Its own tag: an inherited one follows the parent chosen (#499)
      tag: ca?.tag || '',
      key,
      hsm,
      validity: type === 'external' ? null : validity,
      pathLength: pathLength == null ? '' : String(pathLength),
      namedUrls: !!ca?.url_slug,
      ncPermitted: type === 'external' ? [] : ncPermitted,
      ncExcluded: type === 'external' ? [] : ncExcluded,
      digest: autoUnless(hash, row ? row.digest : undefined, null),
      signatureScheme: ca?.signature_scheme === 'pss' ? 'pss' : 'pkcs1v15',
      complianceProfile,
      keyUsage: keyUsage?.length ? keyUsage : null,
      ekuServerAuth,
      ekuKept,
      // How the notice names each kept OID: the server's name, else the OID in parentheses
      ekuNames: Object.fromEntries(ekus.filter((u) => ekuKept.includes(u.oid))
        .map((u) => [u.oid, u.name && u.name !== u.oid ? u.name : `(${u.oid})`])),
      carried,
      duplicate: {
        id: ca?.id ?? null,
        name: ca?.name || ca?.descr || ca?.common_name || '',
        type,
        parent_id: type === 'intermediate' ? (ca?.parent_id ?? null) : null,
        parent_name: type === 'intermediate' ? (issuerCn || ca?.issuer || '') : '',
        hash,
        key_digest: row ? row.digest : undefined,
        ...(file && { file: file.name }),
        notes,
      },
    },
    notes,
  }
}

/** `{ parentId, note }`: the duplicate's parent when the form's picker offers it and it has not expired, else none. */
export function resolveDuplicateParent(duplicate, cas) {
  if (duplicate?.type !== 'intermediate') return { parentId: null }
  const id = duplicate.parent_id
  // An expired parent would sign a certificate already past its end
  const expired = (c) => c.status === 'Expired' || (!!c.valid_to && serverMs(c.valid_to) < Date.now())
  const parent = id != null ? signingCas(cas).find((c) => String(c.id) === String(id) && !expired(c)) : null
  if (parent) return { parentId: String(parent.id) }
  return { parentId: null, note: canote(duplicate.file ? 'parentFromFile' : 'parent', { name: duplicate.parent_name || '' }) }
}

/** `{ providerId, algorithm }` when the duplicate's HSM provider is still listed, else `{ providerId: null, note }`.
 * One not connected is kept: the form shows its state and holds the creation, never a silent local key. */
export function resolveDuplicateHsm(hsm, providers) {
  const provider = hsm?.provider_id != null
    ? (providers || []).find((p) => String(p.id) === String(hsm.provider_id)) : null
  if (provider) return { providerId: String(provider.id), algorithm: hsm.algorithm }
  return { providerId: null, note: canote('hsmProvider', { name: hsm?.provider_name || '' }) }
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
    ...(validity.seconds && { validity_seconds: validity.seconds }),
    ...(validity.noExpiry && { no_expiry: true }),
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
