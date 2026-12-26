/**
 * SCEP and MDM: the state of the service, then its profiles (the default address among them, with its CA's
 * challenge), the enrollment requests, the Intune registrations and the settings. Nothing set up: the assistant.
 */
import { Suspense, useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Navigate, useSearchParams } from 'react-router'
import { Btn, LoadCause, LoadError, PageHead, SkeletonPanel, Zone } from '../components/atelier'
import { SetupEmptyBlock } from '../components/shell/SetupEmptyBlock'
import { usePermission } from '../hooks'
import { lazyWithRetry } from '../navigation/pages'
import { ProtocolStatus, ProtocolStatusWaiting } from './protocols/ProtocolStatus'
import { ViewSwitch } from './protocols/atelierParts'
import { DockSlot, DockSlotProvider } from './protocols/dockSlot'
import ProfilesView from './scep/ProfilesView'
import { useScepData, useScepLists } from './scep/useScepData'

const RequestsView = lazyWithRetry(() => import('./scep/RequestsView'))
const IntuneAppsView = lazyWithRetry(() => import('./scep/IntuneAppsView'))
const ScepSettingsView = lazyWithRetry(() => import('./scep/ScepSettingsView'))
const ScepProfileForm = lazyWithRetry(() => import('./scep/ScepProfileForm'))
const ScepSetupWizard = lazyWithRetry(() => import('./scep/ScepSetupWizard'))

// The profiles are the page's own address; the others stand in ?tab=
const VIEWS = { profiles: 'scep.profiles', requests: 'scep.requests', intune: 'scep.intuneApps', config: 'common.settings' }
// Views of former versions: the challenges of the authorities are now that of the default profile
const FORMER = { challenge: 'item=default', challenges: 'item=default', info: 'tab=config' }
const SETTINGS = '/scep-config?tab=config'

export default function SCEPPage() {
  const [params] = useSearchParams()
  const former = FORMER[params.get('tab')]
  return former ? <Navigate to={`/scep-config?${former}`} replace /> : <DockSlotProvider><ScepPageBody /></DockSlotProvider>
}

function ScepPageBody() {
  const { t } = useTranslation()
  const { hasPermission } = usePermission()
  const canEdit = hasPermission('write:scep')
  const [params, setParams] = useSearchParams()
  const asked = params.get('request') ? 'requests' : params.get('tab')
  const view = Object.hasOwn(VIEWS, asked ?? '') ? asked : 'profiles'
  const data = useScepData()
  const { config, stats, profiles, loading, error, reload } = data
  const [edits, setEdits] = useState({})
  const [registrations, setRegistrations] = useState(undefined)
  // The dialog open: { form: profile|null }, { setup: true, sheetId? } or { app: true }; what the setup created outlives it
  const [dialog, setDialog] = useState(null)
  const [resume, setResume] = useState({})
  const close = () => setDialog(null)
  const { cas, casError, readCas, templates } = useScepLists({ cas: !!(dialog && !dialog.app) || view === 'requests' || view === 'config', templates: !!dialog && !dialog.app })

  // The new view's address carries no object: its dock closes
  const show = (v) => { close(); setParams(v === 'profiles' ? {} : { tab: v }, { replace: true }) }
  const onCreatingApp = useCallback((on) => setDialog(on ? { app: true } : null), [])
  // The setup saved a profile, an app or the validity on its way: every close reads the page again
  const closeSetup = () => { close(); reload() }

  const origin = window.location.origin
  const rows = [
    ...(config.ca_id ? [{
      id: 'default', isDefault: true, name: t('scep.defaultProfile'), url: `${origin}/scep/pkiclient.exe`, enabled: config.enabled, ca_id: config.ca_id,
      ca_name: config.ca_name, auto_approve: config.auto_approve, enrollment_blocked: config.auto_approve_blocked,
    }] : []),
    ...profiles.map((p) => ({ ...p, url: `${origin}/scep/${p.url_slug}/pkiclient.exe` })),
  ]
  const ready = !loading && !error
  const unset = ready && !rows.length
  const setup = { label: t('scep.wizard.open'), icon: 'settings', onClick: () => setDialog({ setup: true }) }
  const adds = canEdit && ready && {
    profiles: !unset && { id: 'scep-new', label: t('scep.newProfile'), onClick: () => setDialog({ form: null }) },
    intune: registrations > 0 && { id: 'scep-app-new', label: t('scep.newIntuneAppShort'), onClick: () => setDialog({ app: true }) },
  }[view]
  const second = adds && view === 'profiles'

  return (
    <>
      <Zone dock={<DockSlot />}>
        <PageHead title={t('common.scep')}
          more={[second && { id: 'setup', ...setup, button: { id: 'scep-wizard-open' } }]}
          actions={adds && <Btn tone="primary" icon="plus" id={adds.id} onClick={adds.onClick}>{adds.label}</Btn>} />
        {loading && <ProtocolStatusWaiting />}
        {ready && !unset && (
          <ProtocolStatus label={t('common.scep')} enabled={config.enabled} turnOn={SETTINGS}
            authority={config.ca_id ? { name: config.ca_name, to: `/cas?item=${config.ca_id}` } : undefined}
            address={config.ca_id ? rows[0].url : undefined}
            lastOperation={stats.last_operation_at} lastFailure={stats.last_failure_at} />
        )}
        <ViewSwitch id="scep-view" label={t('protocols.view')} value={view} onChange={show}
          options={Object.entries(VIEWS).map(([value, label]) => ({
            value, label: t(label), count: ready ? { profiles: rows.length, requests: stats.total, intune: registrations }[value] : undefined,
          }))}>
          <Suspense fallback={<SkeletonPanel label={t('common.loading')} />}>
            {view === 'profiles' && (
              <ProfilesView data={data} rows={rows} onSettings={() => show('config')} onEdit={(form) => setDialog({ form })} onValues={(sheetId) => setDialog({ setup: true, sheetId })}
                error={error && (
                  <LoadError id="scep" journal={hasPermission('read:audit') ? '/audit' : undefined} title={t('messages.errors.loadFailed.scep')} onRetry={reload}
                    cause={<LoadCause error={{ status: error.status, request: error.status && 'GET /api/v2/scep/config', message: error.message }} />} />
                )}
                empty={<SetupEmptyBlock id="scep" icon="globe" title={t('scep.noProfiles')} text={t('scep.emptyProfilesText')} action={canEdit ? { ...setup, primary: true } : undefined} />} />
            )}
            {view === 'requests' && <RequestsView data={data} cas={cas} />}
            {view === 'intune' && <IntuneAppsView creating={!!dialog?.app} onCreating={onCreatingApp} onTotal={setRegistrations} />}
            {view === 'config' && (loading ? <SkeletonPanel label={t('common.loading')} />
              : error ? <LoadError id="scep" title={t('messages.errors.loadFailed.scep')} onRetry={reload} />
                : casError ? <LoadError id="scep-lists" title={t('messages.errors.loadFailed.scep')} cause={<LoadCause error={casError} />} onRetry={readCas} />
                : <ScepSettingsView data={data} cas={cas} edits={edits} onEdits={setEdits} />)}
          </Suspense>
        </ViewSwitch>
      </Zone>
      <Suspense fallback={null}>
        {dialog && !dialog.app && cas && templates && (dialog.setup ? (
          <ScepSetupWizard cas={cas} templates={templates} sheetId={dialog.sheetId ?? null} resume={resume}
            onResume={(patch) => setResume((r) => ({ ...r, ...patch }))} onClose={closeSetup}
            onFinish={(id) => {
              if (dialog.sheetId == null) setResume({})
              closeSetup()
              if (id != null) setParams({ item: String(id) }, { replace: true })
            }}
            onEditProfile={(form) => { reload(); setDialog({ form }) }}
            onOpenConfig={() => { reload(); show('config') }} />
        ) : (
          <ScepProfileForm profile={dialog.form} cas={cas} templates={templates} noChallengeAllowed={!!config.no_challenge_allowed} onClose={close}
            onSaved={() => { close(); reload() }} onManageIntuneApps={() => show('intune')} />
        ))}
      </Suspense>
    </>
  )
}
