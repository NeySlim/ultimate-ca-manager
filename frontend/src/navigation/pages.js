/**
 * Page component of each registry module, lazy so the registry stays light.
 * A key here without a registry entry, or the reverse, fails the registry test.
 */
import { lazy } from 'react'
import { reloadOnce } from '../lib/reloadOnce'

// A module that fails to load is asked for again on the spot
export const importTwice = (importFn) => importFn().catch(() => importFn())

// Failed twice, the code is likely gone with an update: the console reloads, once.
// preload() loads the page ahead; once it is in, the page renders at once, without suspending:
// a page the server drew is taken over by a first render that holds it.
export function lazyWithRetry(importFn) {
  let module = null
  const load = () => importTwice(importFn).catch((error) => {
    reloadOnce()
    throw error
  }).then((m) => (module = m))
  // A thenable that answers at once: React.lazy resolves it in the same render
  const Page = lazy(() => (module ? { then: (resolve) => resolve(module) } : load()))
  Page.preload = load
  // Ahead of a click: a failure is silent, never the reload of load()
  Page.prefetch = () => importFn().then((m) => { module = m }, () => {})
  return Page
}

// The whole guide in a tab of its own (/guide/:chapter), outside the console's frame
export const GuidePage = lazyWithRetry(() => import('../pages/GuidePage'))

export const pages = {
  dashboard: lazyWithRetry(() => import('../pages/OverviewPage')),
  certificates: lazyWithRetry(() => import('../pages/CertificatesPage')),
  'user-certificates': lazyWithRetry(() => import('../pages/UserCertificatesPage')),
  cas: lazyWithRetry(() => import('../pages/CAsPage')),
  csrs: lazyWithRetry(() => import('../pages/CSRsPage')),
  templates: lazyWithRetry(() => import('../pages/TemplatesPage')),
  users: lazyWithRetry(() => import('../pages/UsersGroupsPage')),
  acme: lazyWithRetry(() => import('../pages/ACMEPage')),
  'acme-client': lazyWithRetry(() => import('../pages/ACMEClientPage')),
  scep: lazyWithRetry(() => import('../pages/SCEPPage')),
  est: lazyWithRetry(() => import('../pages/ESTPage')),
  windows: lazyWithRetry(() => import('../pages/WindowsPage')),
  deployment: lazyWithRetry(() => import('../pages/DeploymentPage')),
  tsa: lazyWithRetry(() => import('../pages/TSAPage')),
  'code-signing': lazyWithRetry(() => import('../pages/CodeSigningPage')),
  settings: lazyWithRetry(() => import('../pages/SettingsPage')),
  audit: lazyWithRetry(() => import('../pages/AuditLogsPage')),
  logs: lazyWithRetry(() => import('../pages/SystemLogsPage')),
  operations: lazyWithRetry(() => import('../pages/OperationsPage')),
  tools: lazyWithRetry(() => import('../pages/CertificateToolsPage')),
  account: lazyWithRetry(() => import('../pages/AccountPage')),
  'crl-ocsp': lazyWithRetry(() => import('../pages/CRLOCSPPage')),
  truststore: lazyWithRetry(() => import('../pages/TrustStorePage')),
  rbac: lazyWithRetry(() => import('../pages/RBACPage')),
  hsm: lazyWithRetry(() => import('../pages/HSMPage')),
  policies: lazyWithRetry(() => import('../pages/PoliciesPage')),
  approvals: lazyWithRetry(() => import('../pages/ApprovalsPage')),
  keyRecovery: lazyWithRetry(() => import('../pages/KeyRecoveryPage')),
  reports: lazyWithRetry(() => import('../pages/ReportsPage')),
  discovery: lazyWithRetry(() => import('../pages/DiscoveryPage')),
  'ssh-cas': lazyWithRetry(() => import('../pages/SSHCAsPage')),
  'ssh-certificates': lazyWithRetry(() => import('../pages/SSHCertificatesPage')),
  'ssh-hosts': lazyWithRetry(() => import('../pages/SSHHostsPage')),
}
