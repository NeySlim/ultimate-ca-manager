/**
 * The sections of the settings, in the order and groups of their menu, each loaded when it is opened;
 * and where the sections that left the settings are now. icon: a name of the Atelier set.
 */
import { lazyWithRetry } from '../../navigation/pages'

export const SECTION_GROUPS = [
  { labelKey: 'settings.groups.instance', sections: [
    { id: 'general', labelKey: 'settings.tabs.general', icon: 'settings', Panel: lazyWithRetry(() => import('./panels/GeneralPanel')) },
    { id: 'appearance', labelKey: 'settings.tabs.appearance', icon: 'sun', Panel: lazyWithRetry(() => import('./panels/AppearancePanel')) },
    { id: 'https', labelKey: 'settings.tabs.https', icon: 'cert', Panel: lazyWithRetry(() => import('./panels/HttpsPanel')) },
  ] },
  { labelKey: 'settings.groups.access', sections: [
    { id: 'security', labelKey: 'settings.tabs.security', icon: 'lock', Panel: lazyWithRetry(() => import('./panels/SecurityPanel')) },
    { id: 'sso', labelKey: 'settings.tabs.sso', icon: 'users', Panel: lazyWithRetry(() => import('./panels/SsoPanel')) },
  ] },
  { labelKey: 'settings.groups.alerts', sections: [
    { id: 'email', labelKey: 'settings.tabs.email', icon: 'send', Panel: lazyWithRetry(() => import('./panels/EmailPanel')) },
    { id: 'webhooks', labelKey: 'settings.tabs.webhooks', icon: 'bell', Panel: lazyWithRetry(() => import('./panels/WebhooksPanel')) },
    { id: 'audit', labelKey: 'settings.tabs.audit', icon: 'activity', Panel: lazyWithRetry(() => import('./panels/AuditPanel')) },
    { id: 'ct', labelKey: 'settings.tabs.ct', icon: 'eye', Panel: lazyWithRetry(() => import('./panels/CTPanel')) },
  ] },
  { labelKey: 'settings.groups.maintenance', sections: [
    // An archive holds every key and secret: the API lists, downloads and restores them for admin:system only
    { id: 'backup', labelKey: 'settings.tabs.backup', icon: 'archive', permission: 'admin:system', Panel: lazyWithRetry(() => import('./panels/BackupPanel')) },
    { id: 'scheduler', labelKey: 'settings.tabs.scheduler', icon: 'clock', Panel: lazyWithRetry(() => import('./SchedulerSection')) },
    { id: 'database', labelKey: 'settings.tabs.database', icon: 'server', Panel: lazyWithRetry(() => import('./panels/DatabasePanel')) },
    { id: 'updates', labelKey: 'settings.tabs.updates', icon: 'download', Panel: lazyWithRetry(() => import('./UpdatesSection')) },
  ] },
]

export const sectionHref = (id) => (id === 'general' ? '/settings' : `/settings?tab=${id}`)

// The addresses of the sections that left: what else the address said (a profile, a sort) goes with them
const MOVED = {
  about: ['/settings', 'updates'],
  deploy: ['/deployment', null],
  autoRenewal: ['/deployment', 'renewal'],
  xcepWstep: ['/windows', null],
  adConnector: ['/windows', 'adConnector'],
  microsoftCA: ['/windows', 'microsoftCA'],
}
export function movedTo(id, params) {
  if (!Object.hasOwn(MOVED, id)) return null
  const [path, tab] = MOVED[id]
  const next = new URLSearchParams(params)
  next.delete('tab')
  next.delete('section')
  if (tab) next.set('tab', tab)
  const query = next.toString()
  return query ? `${path}?${query}` : path
}

/** The page that holds a field of the search: a section, or a page of its own. */
const ELSEWHERE = {
  renewal: { labelKey: 'settings.tabs.autoRenewal', href: '/deployment?tab=renewal' },
  autoenrollment: { labelKey: 'settings.tabs.xcepWstep', href: '/windows' },
}
/** Sections of other pages the search still finds by name. */
export const MOVED_SECTIONS = [
  { labelKey: 'settings.tabs.deploy', href: '/deployment' },
  { labelKey: 'settings.tabs.autoRenewal', href: '/deployment?tab=renewal' },
  { labelKey: 'settings.tabs.xcepWstep', href: '/windows' },
  { labelKey: 'settings.tabs.adConnector', href: '/windows?tab=adConnector' },
  { labelKey: 'settings.tabs.microsoftCA', href: '/windows?tab=microsoftCA' },
]
export const placeOf = (field, sections) => {
  const section = sections.find((s) => s.id === field.section)
  return section ? { labelKey: section.labelKey, href: sectionHref(section.id) } : ELSEWHERE[field.section] || null
}
