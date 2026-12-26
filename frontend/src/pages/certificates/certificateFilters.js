/**
 * The filters of the certificates list: the state tabs, the chips of what narrows it (an overview
 * link's included) and the presets kept in the browser. Pure data: the page owns the URL.
 */
import { CERT_STATUSES, INTERVALS, intervalDays } from '../../lib/overviewFilters'
import { sameTag } from '../../lib/caTags'

// The state tabs after « Tous », in the mockup's order; orphan when there are some, archived (no counter) last
export const STATE_VIEWS = ['expiring', 'valid', 'expired', 'revoked']
// The tab of the certificates under a revoked CA (#479): a view of the URL, sent as chain_revoked=true
export const CHAIN_REVOKED = 'chain_revoked'
export const VIEWS = [...CERT_STATUSES, CHAIN_REVOKED]
// One chip for the two filters of the weak-key link
export const WEAK_KEY = 'weak_key'
const INTERVAL_KEYS = Object.values(INTERVALS).flat()
// The values of the validation type filter (`validation` in the URL, `validation_type` for the API)
export const VALIDATION_FILTERS = ['dv', 'ov', 'iv', 'ev', 'none']

export const PRESETS_KEY = 'ucm-certs-presets'

/** A UTC day of an interval chip, in the interface's language. */
function chipDay(date, lang) {
  try { return new Intl.DateTimeFormat(lang, { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${date}T00:00:00Z`)) } catch { return date }
}
export function readPresets() {
  try { const saved = localStorage.getItem(PRESETS_KEY); return saved ? JSON.parse(saved) : [] } catch { return [] }
}

/** What a preset keeps: the filters in use, and the overview link when one is open. */
export function presetOf(inUse, link) {
  const filters = Object.fromEntries(Object.entries(inUse).filter(([, v]) => v.length > 0))
  if (link) filters.link = link
  return filters
}

/**
 * One chip per filter in use: { key, label, remove }, `remove` naming what its cross takes away. An
 * interval and the weak-key link read as one chip each.
 */
export function filterChips({ urlFilters, linkView, viewStatus, savedTemplate, savedTag, caTags, cas, lang }, t) {
  const caName = (v) => { const ca = cas.find((c) => String(c.id) === v); return ca?.name || ca?.common_name || `#${v}` }
  const byKey = {}
  for (const [key, value] of urlFilters) (byKey[key] = byKey[key] || []).push(value)
  const out = []
  // An interval of the overview's calendars reads as one chip: its first and last day included
  for (const [name, [fromKey, toKey]] of Object.entries(INTERVALS)) {
    if (!byKey[fromKey] && !byKey[toKey]) continue
    const { from, last } = intervalDays(byKey[fromKey]?.[0], byKey[toKey]?.[0])
    const day = (d) => chipDay(d, lang)
    let value
    if (from && last) value = from === last ? day(from) : t('overview.filterValue.range', { from: day(from), to: day(last) })
    else value = from ? t('overview.filterValue.since', { date: day(from) }) : t('overview.filterValue.until', { date: day(last) })
    out.push({ key: `interval-${name}`, label: t('table.filterChip', { label: t(`overview.filter.${name}`), value }), remove: [`interval-${name}`] })
  }
  for (const [key, values] of Object.entries(byKey)) {
    if (key === 'live' || key === 'key_bits_below' || INTERVAL_KEYS.includes(key)) continue
    if (key === 'key_algo_prefix' && byKey.key_bits_below) {
      out.push({ key: WEAK_KEY, label: `${t('overview.filter.weak_key')} : ${t('overview.filterValue.weakKey', { algo: values[0], bits: byKey.key_bits_below[0] })}`, remove: [WEAK_KEY] })
      continue
    }
    for (const v of values) {
      out.push({ key: `${key}-${v}`, label: t('table.filterChip', { label: t(`overview.filter.${key}`), value: key === 'ca_id' ? caName(v) : t(`overview.filterValue.${v}`, { defaultValue: v }) }), remove: [key, v] })
    }
  }
  // The template filter lives in the Filters dialog: its chip says it is on
  if (savedTemplate.includes('modified')) {
    out.unshift({ key: 'template', label: t('table.filterChip', { label: t('certificates.template'), value: t('certificates.modifiedFromTemplate') }), remove: ['template'] })
  }
  // The tag's select is gone once no CA carries one: the chip still removes it
  for (const [i, v] of savedTag.entries()) {
    out.unshift({ key: `tag-${i}`, label: t('table.filterChip', { label: t('certificates.caTag'), value: caTags.find((tag) => sameTag(tag, v)) || v || t('cas.tag.untagged') }), remove: ['tag', v] })
  }
  // Several statuses outside a link (an older preset) are no single tab: one chip says them
  if (!linkView && viewStatus.length > 1) {
    out.unshift({ key: 'view', label: t('table.filterChip', { label: t('certificates.state'), value: viewStatus.map((v) => t(`overview.filterValue.${v}`, { defaultValue: v })).join(', ') }), remove: ['view'] })
  }
  return out
}
