/**
 * Key algorithm registry: one row per key the product can generate or accept.
 * Forms read their lists from here; mirror of backend utils/key_algorithms.py.
 */

export const GROUP_RSA = 'rsa'
export const GROUP_NIST = 'nist'
export const GROUP_BRAINPOOL = 'brainpool'
export const GROUP_EDDSA = 'eddsa'
export const GROUP_PQ = 'pq'

// Export formats (ExportModal keys) UCM cannot yet write a post-quantum key into: PKCS#12 and JKS.
// Stored as an exclusion so a format the dialog adds stays open to every other key.
export const PQ_EXPORT_EXCLUDED = ['pkcs12', 'jks']

// Heading of each group, as an i18n key
export const KEY_GROUPS = [
  { id: GROUP_RSA, labelKey: 'common.keyGroups.rsa' },
  { id: GROUP_NIST, labelKey: 'common.keyGroups.nist' },
  { id: GROUP_BRAINPOOL, labelKey: 'common.keyGroups.brainpool' },
  { id: GROUP_EDDSA, labelKey: 'common.keyGroups.eddsa' },
  { id: GROUP_PQ, labelKey: 'common.keyGroups.pq' },
]

const rsa = (bits) => ({
  label: `RSA-${bits}`, bits, family: 'RSA', group: GROUP_RSA, display: `RSA ${bits}`,
  securityLevel: null, digest: 'sha256', fips: true, generate: true, providers: null,
  issue: ['rsa', String(bits)], ca: ['RSA', String(bits)], csr: `RSA ${bits}`,
  curveParam: null, i18nKey: `common.keyTypes.rsa${bits}`,
  sizeKey: `certificates.keySizeRsa${bits}`, csrKey: `csrs.keyRsa${bits}`, exportExcluded: [],
})

const nist = (bits, curve, digest) => ({
  label: `EC-P${bits}`, bits, family: 'EC', group: GROUP_NIST, display: `ECDSA P-${bits}`,
  securityLevel: null, digest, fips: true, generate: true, providers: null,
  issue: ['ecdsa', String(bits)], ca: ['ECDSA', curve], csr: `EC P-${bits}`,
  curveParam: `P-${bits}`, i18nKey: `common.keyTypes.ecdsaP${bits}`,
  sizeKey: `certificates.keyCurveNistP${bits}`, csrKey: `csrs.keyCurveNistP${bits}`, exportExcluded: [],
})

// Brainpool: provider-side generation is PKCS#11 only
const brainpool = (bits) => ({
  label: `EC-BP${bits}`, bits, family: 'EC', group: GROUP_BRAINPOOL, display: `Brainpool P${bits}r1`,
  securityLevel: null, digest: `sha${bits}`, fips: false, generate: true, providers: ['pkcs11'],
  issue: ['ecdsa', `brainpoolP${bits}r1`], ca: ['ECDSA', `brainpoolP${bits}r1`], csr: `EC-BP${bits}`,
  curveParam: `brainpoolP${bits}r1`, i18nKey: null, sizeKey: null, csrKey: null, exportExcluded: [],
})

// fips: true approved by every FIPS module, false by none, null decided by the loaded module
// (EdDSA, ML-DSA), which the server names in the effective policy's fips_key_types

// EdDSA: generated for a CA only (ca), never on an HSM; leaf keys arrive through CSRs
// and enrollment protocols (generate: false)
const eddsa = (label, i18nKey) => {
  const display = label === 'ED25519' ? 'Ed25519' : 'Ed448'
  return {
    label, bits: null, family: 'EDDSA', group: GROUP_EDDSA, display,
    securityLevel: null, digest: null, fips: null, generate: false, providers: [],
    issue: null, ca: ['EdDSA', display], csr: null, curveParam: null, i18nKey, sizeKey: null, csrKey: null,
    exportExcluded: [],
  }
}

// ML-DSA (FIPS 204): software and the HSM types whose provider signs it (not Azure Key
// Vault), no digest; named by algorithmName ('ML-DSA-65 (level 3)'), no i18n keys of its own
export const ML_DSA_PROVIDERS = ['pkcs11', 'openbao', 'google-kms']
// Mapped from the provider's API but not yet run against the real service
export const ML_DSA_UNTESTED_PROVIDERS = ['google-kms']

const mldsa = (param, securityLevel) => ({
  label: `ML-DSA-${param}`, bits: null, family: 'ML-DSA', group: GROUP_PQ, display: `ML-DSA-${param}`,
  securityLevel, digest: null, fips: null, generate: true, providers: ML_DSA_PROVIDERS,
  untestedProviders: ML_DSA_UNTESTED_PROVIDERS,
  issue: ['ml-dsa', param], ca: ['ML-DSA', param], csr: `ML-DSA-${param}`,
  curveParam: null, i18nKey: null, sizeKey: null, csrKey: null,
  exportExcluded: PQ_EXPORT_EXCLUDED,
})

export const KEY_ALGORITHMS = [
  rsa(2048), rsa(3072), rsa(4096),
  nist(256, 'prime256v1', 'sha256'), nist(384, 'secp384r1', 'sha384'), nist(521, 'secp521r1', 'sha512'),
  brainpool(256), brainpool(384), brainpool(512),
  eddsa('ED25519', 'common.keyTypes.ed25519'), eddsa('ED448', 'common.keyTypes.ed448'),
  mldsa('44', 2), mldsa('65', 3), mldsa('87', 5),
]

// Mirror of the ACME client's CERT_KEY_TYPES (contracts/acme_client_key_types.json)
export const ACME_CLIENT_LABELS = ['RSA-2048', 'RSA-4096', 'EC-P256', 'EC-P384', 'EC-BP256', 'EC-BP384',
  'ML-DSA-44', 'ML-DSA-65', 'ML-DSA-87']
export const CSR_LABELS = ['RSA-2048', 'RSA-3072', 'RSA-4096', 'EC-P256', 'EC-P384', 'EC-P521', 'EC-BP256', 'EC-BP384', 'EC-BP512',
  'ML-DSA-44', 'ML-DSA-65', 'ML-DSA-87']
export const TSA_LABELS = ['RSA-3072', 'RSA-2048', 'RSA-4096', 'EC-P256', 'EC-P384', 'EC-BP256', 'EC-BP384',
  'ML-DSA-65', 'ML-DSA-87']

// Key each family starts on, per form; the first entry is the form's default key
export const CA_DEFAULT_LABELS = ['RSA-3072', 'EC-P256', 'ED25519', 'ML-DSA-65']
export const ISSUE_DEFAULT_LABELS = ['RSA-2048', 'EC-P256', 'ML-DSA-65']

export function findAlgorithm(label) {
  return KEY_ALGORITHMS.find(a => a.label === label) || null
}

/** Families a form field ('issue' or 'ca') generates, in registry order, as Select options. */
export function keyFamilyOptions(field) {
  const families = new Map()
  for (const a of KEY_ALGORITHMS) {
    if (a[field] && !families.has(a[field][0])) {
      families.set(a[field][0], { value: a[field][0], label: a.ca?.[0] ?? a.family })
    }
  }
  return [...families.values()]
}

/** [family, size] a form field starts on for *family*, from a *_DEFAULT_LABELS list. */
export function defaultKeyChoice(field, family, defaults) {
  return defaults.map(findAlgorithm).find(a => a?.[field]?.[0] === family)?.[field] ?? null
}

// pyca names P-256 'secp256r1' where the registry keeps OpenSSL's 'prime256v1'
const CURVE_ALIASES = { secp256r1: 'prime256v1' }

/** Row of a stored key spelling ('RSA 2048', 'EC secp384r1', 'Ed25519', 'ML-DSA-65'); null when unknown. */
export function algorithmForKeyType(keyType) {
  if (!keyType) return null
  const row = findAlgorithm(keyType) || KEY_ALGORITHMS.find(a => a.csr === keyType || a.display === keyType)
  if (row) return row
  const { family, spec } = caKeyParts(keyType)
  if (family !== 'EC' && family !== 'ECDSA') return null
  const curve = CURVE_ALIASES[spec] ?? spec
  return KEY_ALGORITHMS.find(a => a.family === 'EC' && (a.ca?.[1] === curve || a.curveParam === curve)) || null
}

/** Name of a row in a form: its i18n key, else 'ML-DSA-65 (level 3)' for a post-quantum key, else its display. */
export function algorithmName(row, t, key = 'i18nKey') {
  if (row[key]) return t(row[key])
  return row.securityLevel ? keyAlgorithmLabel(row.label, t, row.securityLevel) : row.display
}

/** Whether FIPS mode allows *label*: the server's list of what its module approves
 *  (`fipsKeys`, the effective policy's fips_key_types) when known, else every module's verdict. */
export const isFipsApproved = (label, fipsKeys = null) => {
  const row = findAlgorithm(label)
  if (!row) return false
  return Array.isArray(fipsKeys) ? fipsKeys.includes(row.label) : row.fips === true
}

/** Whether this server can use a row: FIPS mode drops what the module does not approve,
 *  a build without ML-DSA (`mldsa: false`, the effective policy's `ml_dsa`) drops ML-DSA. */
export const isUsable = (row, { fips = false, mldsa = true, fipsKeys = null } = {}) =>
  !!row && (!fips || isFipsApproved(row.label, fipsKeys)) && (mldsa || row.family !== 'ML-DSA')

/** Name of a key type as the lists of choice write it; the label itself outside the registry, null without one. */
export const keyTypeName = (label) => (label ? findAlgorithm(label)?.display || label : null)

export const isBrainpool = (label) => findAlgorithm(label)?.group === GROUP_BRAINPOOL

/** Whether *label* on HSM type *provider* is mapped but not yet tested against the service. */
export const isUntestedOn = (label, provider) =>
  !!provider && !!findAlgorithm(label)?.untestedProviders?.includes(provider)

// SLH-DSA is read by OID only (no registry row): its API name starts 'SLH-DSA-'
export const isPostQuantum = (label) =>
  !!label && (findAlgorithm(label)?.group === GROUP_PQ || String(label).startsWith('SLH-DSA-'))

/** Export format keys a key algorithm cannot use; none when the key is unknown. */
export function exportExcludedFor(keyAlgorithm) {
  const row = findAlgorithm(keyAlgorithm)
  if (row) return row.exportExcluded
  return isPostQuantum(keyAlgorithm) ? PQ_EXPORT_EXCLUDED : []
}

export const isExportFormatAllowed = (keyAlgorithm, format) => !exportExcludedFor(keyAlgorithm).includes(format)

/** 'ML-DSA-65 (level 3)' for a post-quantum key, the name as is otherwise; null without one. */
export function keyAlgorithmLabel(name, t, securityLevel) {
  if (!name) return null
  const level = securityLevel ?? findAlgorithm(name)?.securityLevel
  return isPostQuantum(name) && level ? t('common.keyAlgorithmLevel', { name, level }) : name
}

/** Family and size of a CA key_type ('RSA 2048', 'EC secp384r1'); a post-quantum label has no size. */
export function caKeyParts(keyType) {
  if (!keyType) return { family: null, spec: null }
  const space = keyType.indexOf(' ')
  if (space < 0) return { family: keyType, spec: null }
  return { family: keyType.slice(0, space), spec: keyType.slice(space + 1) }
}

/**
 * Algorithms a form may offer. `labels` restricts and orders the list, `generate`
 * keeps keys the product creates, `provider` keeps what that HSM type can hold,
 * and `fips` / `fipsKeys` / `mldsa` drop what this server cannot use (see isUsable).
 */
export function listAlgorithms({ labels, generate = false, provider, fips = false, mldsa = true, fipsKeys = null } = {}) {
  const rows = labels ? labels.map(findAlgorithm).filter(Boolean) : KEY_ALGORITHMS
  return rows.filter(a =>
    (!generate || a.generate)
    && isUsable(a, { fips, mldsa, fipsKeys })
    && (provider === undefined || a.providers == null || a.providers.includes(provider)))
}

const DIGEST_ORDER = ['sha256', 'sha384', 'sha512']
/** The stronger SHA-2 of *a* and *b*, skipping a missing one (issuance_defaults.stronger_digest). */
export function strongerDigest(a, b) {
  if (!a || !b) return a || b
  return DIGEST_ORDER.indexOf(a) >= DIGEST_ORDER.indexOf(b) ? a : b
}

/** Digest a parent of key type *keyType* signs with: none when the type is missing, sha256 for one outside the registry. */
export function parentDigestFor(keyType) {
  if (!keyType) return undefined
  const row = algorithmForKeyType(keyType)
  return row ? row.digest : 'sha256'
}

/** Default digest for a CA key ('ECDSA' + 'secp384r1'), sha256 when unknown. */
export function defaultDigestFor(keyAlgo, keySize) {
  const row = KEY_ALGORITHMS.find(a => a.ca && a.ca[0] === keyAlgo && a.ca[1] === keySize)
  return row?.digest || 'sha256'
}

/**
 * Select options (value = label) with a group heading per family once the list spans
 * several groups. `labelOf(algo)` names one row, `valueOf(algo)` is its option value.
 */
export function groupedOptions(algorithms, t, labelOf = (a) => a.display, valueOf = (a) => a.label) {
  const groups = new Set(algorithms.map(a => a.group))
  return algorithms.map(a => ({
    value: valueOf(a),
    label: labelOf(a),
    ...(groups.size > 1 ? { group: t(KEY_GROUPS.find(g => g.id === a.group).labelKey) } : {}),
  }))
}
