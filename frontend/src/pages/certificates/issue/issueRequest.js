/**
 * From the entries of the issue form to its request: what is wrong with them (`issueErrors`), then the
 * body sent (`issueRequest`). `ctx` holds the entries (`d`) and what the page derives from them.
 */
import { DAY_SECONDS, durationBody, durationProblem } from '../../../lib/duration'
import { getSanValidationError } from '../../../lib/sanValidate'
import { customExtensionsPayload } from '../../../lib/customExtensions'
import { daysRemaining, formatDate } from '../../../lib/utils'
import { LAST_FINITE_DATE } from '../../../lib/expiry'
import { findAlgorithm } from '../../../lib/keyAlgorithms'
import { LEAF_KEY_USAGES } from '../../../lib/keyUsages'
import { P, SAN_LABEL, SUBJECT_KEYS, UCM_EXTENSIONS, num } from './issueForm'
import { SAN_FIELDS } from './describeRequest'

const durationOf = (d) => ({ amount: d.validity_days, unit: d.validity_unit || 'days' })

function extensionErrors(e, d, t) {
  const { errors: found } = customExtensionsPayload(d.customExt)
  d.customExt.forEach((row, i) => {
    const oid = String(row.oid || '').trim()
    const err = found[i]
    if (err === 'customExtensions.invalidOid') e[`ext-${i}`] = t(`${P}extOidInvalid`)
    else if (UCM_EXTENSIONS[oid]) e[`ext-${i}`] = t(`${P}extOidReserved`, { oid, name: UCM_EXTENSIONS[oid] })
    else if (err === 'customExtensions.duplicateOid') e[`ext-${i}`] = t(err)
    else if (err === 'customExtensions.emptyValue') e[`extv-${i}`] = t(`${P}extValueRequired`)
    else if (err) e[`extv-${i}`] = t(err)
  })
}

/** The refusals of the entries, by field, in the order of the fields on screen. */
export function issueErrors(ctx) {
  const { t, d, caLabel, selectedCa, caExpiry, maxDays, bound: caBound, today, noExpiry, csrMode, noKeyAllowed, enforcedSanTypes, template, autoSans } = ctx
  const daysError = (value, max, bound) => {
    const problem = durationProblem(value, { max: max * DAY_SECONDS })
    if (problem === 'invalid') return value.unit === 'days' && bound ? t(`${P}validityInvalid`, { max: num(max) }) : t('common.duration.invalid')
    if (problem === 'tooShort') return t('common.duration.tooShort')
    if (problem === 'tooLong') {
      return bound ? t(`${P}validityTooLongCa`, { ca: caLabel(selectedCa), date: formatDate(caExpiry, { time: false }), max: num(max) })
        : t('common.duration.pastEnd')
    }
    return null
  }

  const e = {}
  // In the order of the fields on screen: the first one in error takes the focus
  if (!d.ca_id) e.ca = t(`${P}caRequired`)
  if (!csrMode && !d.cn.trim()) e.cn = t(`${P}cnRequired`)
  if (csrMode && !d.csr.includes('BEGIN CERTIFICATE REQUEST')) e.csr = t(`${P}csrInvalid`)
  if (noKeyAllowed && !csrMode) e.key = t('certificates.noKeyTypeAllowedByPolicy')
  if (noExpiry) {
    // nothing to check: the CA has no end either
  } else if (d.validityMode === 'date') {
    // A date that names the no-expiry day is no finite end: never sent as a duration of a day
    if (d.expiry_date > LAST_FINITE_DATE || d.expiry_date.length > LAST_FINITE_DATE.length) {
      e.days = t(`${P}dateNoExpiry`)
    } else if (!d.expiry_date || d.expiry_date <= today || (caExpiry && d.expiry_date > caExpiry)) {
      e.days = caExpiry ? t(`${P}dateInvalidCa`, { date: formatDate(caExpiry, { time: false }) }) : t(`${P}dateInvalid`)
    }
  } else {
    const err = daysError(durationOf(d), maxDays, caBound)
    if (err) e.days = err
  }
  d.sans.forEach((s, i) => {
    if (!s.value.trim()) return
    if (enforcedSanTypes && !enforcedSanTypes.includes(s.type)) {
      e[`san-${i}`] = t(`${P}sanTypeRefused`, { type: SAN_LABEL[s.type], template: template?.name })
      return
    }
    if (getSanValidationError(s.type, s.value, { i18nNs: 'certificates' })) e[`san-${i}`] = t(`${P}sanInvalid.${s.type}`)
  })
  if (!e.cn) {
    const autoErr = autoSans.map((s) => getSanValidationError(s.type, s.value, { i18nNs: 'certificates' })).find(Boolean)
    if (autoErr) e.cn = t(autoErr.key, autoErr.params)
  }
  if (!csrMode && ['encipherOnly', 'decipherOnly'].some((k) => d.key_usage.includes(k)) && !d.key_usage.includes('keyAgreement')) {
    e.keyUsage = t(`${P}keyUsageNeedsAgreement`)
  }
  extensionErrors(e, d, t)
  return e
}

/** What is sent: `{ kind: 'issue' | 'csr', body, csr? }`. */
export function issueRequest({ d, noExpiry, csrMode, autoSans, isHybrid, hybridChoice }) {
  // An end date is whole days; a duration goes as validity_days in days, validity_seconds in another unit
  const validityFields = () => (noExpiry ? { no_expiry: true } : d.validityMode === 'date' && d.expiry_date
      ? { validity_days: Math.max(1, daysRemaining(d.expiry_date) ?? 1) } : durationBody(durationOf(d)))

  const buckets = Object.fromEntries(SAN_FIELDS.map(([field]) => [field, []]))
  const push = (type, value) => {
    const v = value.trim()
    const list = buckets[`san_${type}`]
    if (v && list && !list.includes(v)) list.push(v)
  }
  autoSans.forEach((s) => push(s.type, s.value))
  d.sans.forEach((s) => push(s.type, s.value))
  const sanBody = Object.fromEntries(Object.entries(buckets).filter(([, v]) => v.length))
  const extEntries = customExtensionsPayload(d.customExt).entries
  const common = {
    ca_id: d.ca_id,
    ...validityFields(),
    cert_type: d.cert_type,
    ...sanBody,
    ...(d.template && { template_id: parseInt(d.template, 10) }),
    ...(d.extra_ekus.length && { extra_ekus: d.extra_ekus }),
    ...(extEntries.length && { custom_extensions: extEntries }),
  }
  if (csrMode) return { kind: 'csr', body: common, csr: d.csr.trim() }
  const pair = findAlgorithm(d.key)?.issue
  const subject = Object.fromEntries(SUBJECT_KEYS.filter((k) => d.subject[k]?.trim()).map((k) => [k, d.subject[k].trim()]))
  const body = {
    ca_id: d.ca_id,
    cn: d.cn.trim(),
    cert_type: d.cert_type,
    ...(d.description.trim() && { description: d.description.trim() }),
    ...subject,
    ...(pair && { key_type: pair[0], key_size: pair[1] }),
    ...(isHybrid && {
      key_type: findAlgorithm(hybridChoice.classical).issue[0],
      key_size: findAlgorithm(hybridChoice.classical).issue[1],
      hybrid: { classical: hybridChoice.classical, pq: hybridChoice.pq },
    }),
    ...validityFields(),
    ...sanBody,
    ...(d.template && { template_id: parseInt(d.template, 10) }),
    ...(d.ocsp_must_staple && { ocsp_must_staple: true }),
    ...(d.key_usage.length && { key_usage: LEAF_KEY_USAGES.filter((k) => d.key_usage.includes(k)) }),
    ...(d.extra_ekus.length && { extra_ekus: d.extra_ekus }),
    ...(extEntries.length && { custom_extensions: extEntries }),
  }
  return { kind: 'issue', body }
}
