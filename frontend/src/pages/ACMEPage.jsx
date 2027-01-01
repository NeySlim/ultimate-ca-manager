/**
 * The ACME server: its state line, then the accounts its clients opened, their orders, the domains, EAB
 * credentials and devices it accepts, the certificates it issued, and its settings last. Each view reads what it
 * shows; the counters of the tabs come with the state (/acme/stats). The ACME client is /acme-client.
 */
import { Suspense, useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Navigate, useSearchParams } from 'react-router'
import { Zone, Btn, LoadError, PageHead, SkeletonPanel } from '../components/atelier'
import { acmeService } from '../services'
import { useNotification } from '../contexts'
import { usePermission } from '../hooks'
import { publicBaseUrl } from '../lib/utils'
import { lazyWithRetry } from '../navigation/pages'
import AccountsView from './acme/server/AccountsView'
import { clientAddress } from './acme/formerViews'
import { ProtocolStatus, ProtocolStatusWaiting } from './protocols/ProtocolStatus'
import { ViewSwitch } from './protocols/atelierParts'
import { DockSlot, DockSlotProvider } from './protocols/dockSlot'
import { titleKey } from '../navigation/registry'

const LocalOrdersView = lazyWithRetry(() => import('./acme/server/LocalOrdersView'))
const LocalDomainsView = lazyWithRetry(() => import('./acme/server/LocalDomainsView'))
const EabView = lazyWithRetry(() => import('./acme/server/EabView'))
const DevicesView = lazyWithRetry(() => import('./acme/server/DevicesView'))
const IssuedCertificatesView = lazyWithRetry(() => import('./acme/IssuedCertificatesView'))
const ServerSettingsView = lazyWithRetry(() => import('./acme/server/ServerSettingsView'))

// The views, their names and the figure of /acme/stats each tab counts; the accounts are the page's own address
const VIEWS = [
  ['accounts', 'acme.views.accounts', 'total_accounts'], ['localorders', 'acme.views.localorders', 'total_orders'],
  ['localdomains', 'acme.views.localdomains', 'local_domains'], ['eab', 'acme.views.eab', 'eab_credentials'],
  ['devices', 'acme.views.devices', 'devices'], ['history', 'common.certificates', 'issued_certificates'], ['config', 'common.settings'],
]
// The button of a view that adds to it; an empty view offers it itself
const ADDS = {
  accounts: { id: 'acme-new-account', label: 'acme.newAccount' },
  localdomains: { label: 'acme.addDomain', primary: true },
  eab: { label: 'acme.eab.new', primary: true },
  devices: { id: 'acme-device-add', label: 'acme.devices.add', primary: true },
}

export default function ACMEPage() {
  const [params] = useSearchParams()
  const client = clientAddress(params)
  return client ? <Navigate to={client} replace /> : <AcmeServer />
}

function AcmeServer() {
  const { t } = useTranslation()
  const { showError } = useNotification()
  const { canWrite } = usePermission()
  const [params, setParams] = useSearchParams()
  const asked = params.get('tab')
  const view = VIEWS.some(([v]) => v === asked) ? asked : 'accounts'
  const [settings, setSettings] = useState(null)
  const [stats, setStats] = useState(null)
  // What a view just counted, over the figures read with the state
  const [counts, setCounts] = useState({})
  const [creating, setCreating] = useState(false)

  const loadStats = useCallback(() => acmeService.getStats().then((res) => setStats(res.data || {})).catch(() => setStats({})), [])
  const loadSettings = useCallback(() => acmeService.getSettings().then((res) => { setSettings(res.data || {}) })
    // A later read that fails keeps what is shown, and what is being edited
    .catch((error) => { setSettings((s) => (s && !s.failed ? s : { failed: true })); showError(error.message || t('messages.errors.loadFailed.acme')) }), []) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { loadSettings(); loadStats() }, [loadSettings, loadStats])

  // The new view's address carries no object: its dock closes
  const show = (v) => { setCreating(false); setParams(v === 'accounts' ? {} : { tab: v }, { replace: true }) }
  const onTotal = useCallback((n) => setCounts((c) => (c[view] === n ? c : { ...c, [view]: n })), [view])

  const count = (v) => counts[v] ?? stats?.[VIEWS.find(([id]) => id === v)[2]]
  const add = canWrite('acme') && ADDS[view]
  const offered = add && (view === 'accounts' || count(view) > 0)
  const open = () => setCreating(true)
  const base = settings && publicBaseUrl(settings.acme_public_base_url, '/acme')
  const signer = settings?.signing_ca
  const known = { onTotal, creating, onCreating: setCreating, needsCa: settings && !settings.failed && !signer, profileNames: Object.keys(settings?.profiles || {}) }

  return (
    <DockSlotProvider>
      <Zone dock={<DockSlot />}>
        <PageHead title={t(titleKey('acme'))}
          more={[offered && !add.primary && { id: 'add', icon: 'plus', label: t(add.label), write: true, button: { id: add.id }, onClick: open }]}
          actions={offered && add.primary && <Btn tone="primary" icon="plus" id={add.id} onClick={open}>{t(add.label)}</Btn>} />
        {!settings && <ProtocolStatusWaiting />}
        {settings && !settings.failed && (
          <ProtocolStatus label={t('common.acmeServer')} enabled={settings.enabled} turnOn="/acme?tab=config" needsCa={signer ? undefined : '/acme?tab=config'}
            authority={signer && { name: signer.name, to: `/cas?item=${signer.id}` }}
            address={`${base}/directory`}
            lastOperation={stats?.last_operation_at} lastFailure={stats?.last_failure_at} />
        )}
        <ViewSwitch id="acme-view" label={t('protocols.view')} value={view} onChange={show}
          options={VIEWS.map(([v, label]) => ({ value: v, label: t(label), count: count(v) }))}>
          <Suspense fallback={<SkeletonPanel label={t('common.loading')} />}>
            {view === 'accounts' && <AccountsView {...known} accountKeyTypes={settings?.account_key_types} />}
            {view === 'localorders' && <LocalOrdersView onTotal={onTotal} />}
            {view === 'localdomains' && <LocalDomainsView {...known} />}
            {view === 'eab' && <EabView {...known} />}
            {view === 'devices' && <DevicesView {...known} />}
            {view === 'history' && <IssuedCertificatesView source="acme" onTotal={onTotal} />}
            {view === 'config' && (!settings ? <SkeletonPanel label={t('common.loading')} />
              : settings.failed ? <LoadError id="acme-settings" title={t('messages.errors.loadFailed.acme')} onRetry={loadSettings} />
                : <ServerSettingsView settings={settings} onSaved={() => { loadStats(); return loadSettings() }} />)}
          </Suspense>
        </ViewSwitch>
      </Zone>
    </DockSlotProvider>
  )
}
