/**
 * Public certificates: UCM as the client of an outside authority (Let's Encrypt, ZeroSSL, any ACME CA). Its
 * orders first, then the accounts, DNS providers and domains they use, the proxy that relays the requests of
 * other clients, the certificates obtained, and the settings last. The ACME server is /acme.
 */
import { Suspense, useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useSearchParams } from 'react-router'
import { Zone, Btn, EmptyBlock, LoadCause, LoadError, PageHead, SkeletonPanel } from '../components/atelier'
import { usePermission } from '../hooks'
import { publicBaseUrl } from '../lib/utils'
import { lazyWithRetry } from '../navigation/pages'
import { clientActivity, isUnset, useClientData } from './acme/client/useClientData'
import OrdersView from './acme/client/OrdersView'
import { proxyAccount, proxyDirectoryUrl, proxyIsUnset } from './acme/proxySetup'
import { ProtocolStatus, ProtocolStatusWaiting } from './protocols/ProtocolStatus'
import { ViewSwitch } from './protocols/atelierParts'
import { DockSlot, DockSlotProvider } from './protocols/dockSlot'
import { titleKey } from '../navigation/registry'

const CaAccountsView = lazyWithRetry(() => import('./acme/client/CaAccountsView'))
const DnsProvidersView = lazyWithRetry(() => import('./acme/client/DnsProvidersView'))
const DomainsView = lazyWithRetry(() => import('./acme/client/DomainsView'))
const ProxyView = lazyWithRetry(() => import('./acme/client/ProxyView'))
const ClientSettingsView = lazyWithRetry(() => import('./acme/client/ClientSettingsView'))
const IssuedCertificatesView = lazyWithRetry(() => import('./acme/IssuedCertificatesView'))
const RequestCertificateDialog = lazyWithRetry(() => import('./acme/client/RequestCertificateDialog'))
const ProxyAssistant = lazyWithRetry(() => import('./acme/client/ProxyAssistant'))

// The orders are the page's own address; the others stand in ?tab=
const VIEWS = {
  orders: 'acme.views.localorders', accounts: 'acme.clientAccounts', dns: 'acme.views.dns', domains: 'acme.views.localdomains',
  proxy: 'acme.acmeProxy', history: 'common.certificates', config: 'common.settings',
}
// What each view shows of the page's readings: without it, the view says so in place of an empty list or default settings
const NEEDS = { orders: ['orders'], accounts: ['accounts'], dns: ['providers'], domains: ['domains'], proxy: ['settings', 'accounts'], config: ['settings'] }
const ADDS = { accounts: 'acme.addUpstreamCa', dns: 'common.addDnsProvider', domains: 'acme.addDomain' }

export default function ACMEClientPage() {
  const { t } = useTranslation()
  const { canWrite } = usePermission()
  const writable = canWrite('acme')
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()
  const view = Object.hasOwn(VIEWS, params.get('tab') ?? '') ? params.get('tab') : 'orders'
  const data = useClientData()
  const { orders, accounts, settings, loading, ready, errors, reload } = data
  const unread = (v) => NEEDS[v]?.map((name) => errors[name]).find(Boolean)
  const [obtained, setObtained] = useState(undefined)
  // The dialog open over the page: `add` (the view's own form), `request` or `proxy`
  const [dialog, setDialog] = useState(null)
  // What the assistant created survives its close: opened again, it starts from there
  const [resume, setResume] = useState({})
  const onCreating = useCallback((on) => setDialog(on ? 'add' : null), [])
  const setupProxy = () => setDialog('proxy')

  // The new view's address carries no object: its dock closes
  const show = (v) => { setDialog(null); setParams(v === 'orders' ? {} : { tab: v }, { replace: true }) }
  // Every close of the assistant reads the page again: its steps saved providers, domains, accounts and settings
  const closeProxy = (v) => { setDialog(null); if (v) show(v); reload() }
  const requested = (order) => {
    setDialog(null)
    reload()
    if (order) setParams({ item: String(order.id) }, { replace: true })
  }

  const unset = isUnset(data)
  const listed = { accounts, dns: data.providers, domains: data.domains }[view]
  const noProxy = proxyIsUnset(settings, accounts)
  const actions = writable && !loading && !unset && {
    request: view === 'orders' && orders.length > 0,
    add: listed?.length > 0,
    proxy: view === 'orders' && ready && noProxy ? 'secondary' : view === 'proxy' && ready && !noProxy,
  }
  const request = { label: t('acme.requestCertificate'), icon: 'plus', onClick: () => setDialog('request'), write: true, disabled: !ready }
  const empty = unset
    ? <EmptyBlock id="acme-client" icon="cert" title={t('acme.clientEmptyTitle')} text={t('acme.clientEmptyText')} action={writable ? [
      { label: t('acme.proxyWizard.open'), icon: 'settings', onClick: setupProxy, primary: true, disabled: !ready }, request,
    ] : undefined} />
    : <EmptyBlock id="acme-client-orders" icon="refresh" title={t('acme.noCertificateOrders')} text={t('acme.clientEmptyText')}
      action={writable ? { ...request, primary: true } : undefined} />
  const { operation, failure } = clientActivity(orders)
  const authority = accounts.find((a) => a.is_default) || accounts[0]
  const known = { data, creating: dialog === 'add', onCreating }
  const counts = {
    orders: data.partial?.total ?? orders.length, accounts: accounts.length, dns: data.providers.length, domains: data.domains.length, history: obtained,
  }
  // Before the first answer the tabs say no number; a reading again keeps the last one
  const fresh = loading && !ready

  return (
    <DockSlotProvider>
      <Zone dock={<DockSlot />}>
        <PageHead title={t(titleKey('acme-client'))}
          more={[actions?.proxy && { id: 'proxy', icon: 'settings', label: t('acme.proxyWizard.open'), button: { id: 'acme-proxy-setup' }, onClick: setupProxy }]}
          actions={<>
            {actions?.request && <Btn tone="primary" icon="plus" id="acme-request" disabled={!ready || undefined} onClick={request.onClick}>{request.label}</Btn>}
            {actions?.add && <Btn tone="primary" icon="plus" id="acme-add" onClick={() => setDialog('add')}>{t(ADDS[view])}</Btn>}
          </>} />
        {loading && !ready && <ProtocolStatusWaiting />}
        {ready && !unset && (
          <ProtocolStatus label={t('common.acmeClient')} stateLabel={t('acme.autoRenewal')} enabled={settings.renewal_enabled !== false} turnOn="/acme-client?tab=config"
            authority={authority && { name: authority.label, to: `/acme-client?tab=accounts&item=${authority.id}` }}
            addressLabel={t('acme.proxyAddress')}
            address={noProxy ? undefined : proxyDirectoryUrl(publicBaseUrl(settings.acme_proxy_public_base_url, '/acme/proxy'),
              proxyAccount(settings, accounts) || accounts.find((a) => a.proxy_enabled))}
            lastOperation={operation} lastFailure={failure} />
        )}
        <ViewSwitch id="acme-client-view" label={t('protocols.view')} value={view} onChange={show}
          options={Object.entries(VIEWS).map(([v, label]) => ({ value: v, label: t(label), count: fresh || unread(v) ? undefined : counts[v] }))}>
          {unread(view) ? loading ? <SkeletonPanel label={t('common.loading')} /> : (
            <LoadError id="acme-client" title={t('messages.errors.loadFailed.acme')} cause={<LoadCause error={unread(view)} />} onRetry={reload} />
          ) : <Suspense fallback={<SkeletonPanel label={t('common.loading')} />}>
            {view === 'orders' && <OrdersView data={data} empty={empty} />}
            {view === 'accounts' && <CaAccountsView {...known} />}
            {view === 'dns' && <DnsProvidersView {...known} />}
            {view === 'domains' && <DomainsView {...known} />}
            {view === 'proxy' && (fresh ? <SkeletonPanel label={t('common.loading')} /> : <ProxyView data={data} onSetup={setupProxy} setupDisabled={!ready} />)}
            {view === 'history' && <IssuedCertificatesView source="external" onTotal={setObtained} />}
            {view === 'config' && (fresh ? <SkeletonPanel label={t('common.loading')} /> : <ClientSettingsView settings={settings} onSaved={reload} />)}
          </Suspense>}
        </ViewSwitch>
      </Zone>
      <Suspense fallback={null}>
        {dialog === 'request' && ready && <RequestCertificateDialog data={data} onClose={() => setDialog(null)} onRequested={requested} />}
        {dialog === 'proxy' && ready && (
          <ProxyAssistant data={data} resume={resume} onResume={(patch) => setResume((r) => ({ ...r, ...patch }))} onClose={() => closeProxy()}
            onOpenEab={() => navigate('/acme?tab=eab')}
            onFinish={() => { setResume((r) => ({ ...r, step: 0 })); closeProxy('proxy') }} />
        )}
      </Suspense>
    </DockSlotProvider>
  )
}
