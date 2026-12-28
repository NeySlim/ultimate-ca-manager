/**
 * HSM: the mockup's hsm module, a simplePage() list (Type, Clés, Dernier contrôle, État) with its
 * one-object dock, on the server's providers. What the product has more (search and type filter,
 * test, key sync, the keys and the configuration of a provider, creation, edit and removal) takes
 * the mockup's toolbar, dock actions, record rows and further dock tabs.
 */
import { useState, useEffect, useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import {
  Zone, ActionMenu, Icon, Btn, Pill, PageHead, Toolbar, SearchField, FilterChips, FilterSelect, ListView, Dock, DockBody,
  Section, Facts, RecordList, RecordRow, LoadError, LoadCause, EmptyBlock, NoMatch, useClientList, useSortParam,
} from '../components/atelier'
import { useNotification } from '../contexts'
import { usePermission, usePersistedState } from '../hooks'
import { useDockSelection } from '../components/atelier/useDockParam'
import { hsmService } from '../services'
import { useFipsMode } from '../lib/policyAlgorithms'
import { dateTimeOf } from './admin/adminDates'
import { copyRow, fact } from '../components/atelier/facts'
import { askDeletion } from '../lib/confirmDeletion'
import { KeyModal, PROVIDER_TYPES, Pkcs11Notice, ProviderModal } from './hsm/HsmModals'
import { titleKey } from '../navigation/registry'

// The provider's status as the server records it after a test; the state chips keep this order
const STATES = { connected: 'good', suspended: 'bad', error: 'bad', disconnected: 'muted', unknown: 'muted' }
const stateOf = (p) => (p.suspended ? 'suspended' : STATES[p.status] ? p.status : 'unknown')
// Why the module cannot be used, as the server names it (failure_cause, details.reason)
const CAUSES = ['credentials_refused', 'suspended', 'timeout', 'unreachable', 'busy']
const typeLabel = (p) => PROVIDER_TYPES.find((x) => x.value === p.provider_type)?.label || p.provider_type
// Named configuration: by name, kept in the address
const BY_NAME = { key: 'name', asc: true }
const SORT_KEYS = ['name', 'type', 'keys', 'checked', 'state']

// Everything the sync route reports: counts, then what was kept or changed and why
export function syncKeysMessage(t, d) {
  const parts = [t('messages.success.hsm.keysSynced', {
    added: d.added || 0, removed: d.removed || 0, unchanged: d.unchanged || 0,
  })]
  if (d.listing_errors > 0) {
    parts.push(t('messages.success.hsm.keysSyncedUnreadable', { count: d.listing_errors }))
    // A partial listing keeps every missing key, not only those an authority holds
    if (d.missing_kept > 0) parts.push(t('messages.success.hsm.keysSyncedMissingKept', { count: d.missing_kept }))
  } else if (d.missing_kept > 0) {
    parts.push(t('messages.success.hsm.keysSyncedKept', { count: d.missing_kept }))
  }
  const changed = (d.changed_referenced_key_ids || []).length
  if (changed > 0) parts.push(t('messages.success.hsm.keysSyncedChanged', { count: changed }))
  return { text: parts.join(' '), notable: parts.length > 1 }
}

/** The configuration of a provider, per type, as terms and values; secrets never shown. */
export function ProviderConfig({ provider: p }) {
  const { t } = useTranslation()
  const items = {
    pkcs11: [
      [t('hsm.pkcs11Config.slotId'), p.pkcs11_slot_id ?? 'Auto'],
      fact(t('hsm.pkcs11Config.token'), p.pkcs11_token_label),
      copyRow(t('hsm.pkcs11Config.libraryPath'), p.pkcs11_library_path, 'url'),
    ],
    'aws-cloudhsm': [
      copyRow(t('hsm.awsConfig.clusterId'), p.aws_cluster_id),
      fact(t('hsm.pkcs11Config.tokenLabel'), p.pkcs11_token_label),
      fact(t('hsm.awsConfig.cryptoUser'), p.aws_crypto_user),
    ],
    'azure-keyvault': [
      copyRow(t('hsm.azureConfig.vaultUrl'), p.azure_vault_url, 'url'),
      copyRow(t('hsm.azureConfig.tenant'), p.azure_tenant_id, undefined, { long: true }),
      copyRow(t('hsm.azureConfig.client'), p.azure_client_id, undefined, { long: true }),
    ],
    'google-kms': [
      fact(t('hsm.gcpConfig.project'), p.gcp_project_id),
      fact(t('hsm.gcpConfig.location'), p.gcp_location),
      fact(t('hsm.gcpConfig.keyRing'), p.gcp_keyring),
    ],
    openbao: [
      copyRow(t('hsm.openbaoConfig.url'), p.openbao_url, 'url'),
      [t('hsm.openbaoConfig.mountPath'), p.openbao_mount_path || 'transit'],
      p.openbao_namespace && [t('hsm.openbaoConfig.namespace'), p.openbao_namespace],
    ],
  }[p.provider_type] || []
  items.push([t('hsm.callTimeout'), String(p.call_timeout ?? 15)])
  return <div className="module-detail"><Section title={t('common.config')}><Facts items={items} /></Section></div>
}

// Providers served by the PKCS#11 driver record what their module reports
const PKCS11_DRIVEN = ['pkcs11', 'aws-cloudhsm']

export function ModuleSection({ provider, fips }) {
  const { t } = useTranslation()
  if (!PKCS11_DRIVEN.includes(provider.provider_type)) return null
  const m = provider.module_info
  if (!m && provider.suspended) return null  // no test to invite to
  return (
    <Section title={t('hsm.module.title')}>
      {fips && provider.softhsm && <p className="notice warn"><Icon name="warning" /><span>{t('hsm.module.softhsmFips')}</span></p>}
      {m ? (
        <Facts items={[
          fact(t('hsm.module.library'), m.library), fact(t('hsm.module.manufacturer'), m.manufacturer),
          fact(t('hsm.module.libraryVersion'), m.library_version), fact(t('hsm.module.firmwareVersion'), m.firmware_version),
        ]} />
      ) : <p className="muted small">{t('hsm.module.notRead')}</p>}
    </Section>
  )
}

/** Why the module cannot be used, since when, and what ends it. */
function FailureNotice({ provider: p, locale }) {
  const { t } = useTranslation()
  if (!p.failure_cause && !p.error_message) return null
  const known = CAUSES.includes(p.failure_cause)
  return (
    <div className={`notice ${p.suspended ? 'bad' : 'warn'}`} id="hsm-error" role="status"><Icon name="warning" />
      <div>
        <strong>{known ? t(`hsm.failure.${p.failure_cause}`) : t('hsm.connectionError')}</strong>
        <p>{p.suspended ? t('hsm.suspendedWhat') : known ? t('hsm.failingWhat') : p.error_message}</p>
        {known && !p.suspended && p.error_message && <p className="muted small">{p.error_message}</p>}
        {p.failing_since && <p className="muted small">{t('hsm.failingSince', { date: dateTimeOf(p.failing_since, locale) })}</p>}
      </div>
    </div>
  )
}

const HSM_SECTIONS = ['overview', 'keys', 'config']

export default function HSMPage() {
  const { t, i18n } = useTranslation()
  const locale = i18n.language || 'en'
  const fips = useFipsMode()
  const { canWrite, canDelete } = usePermission()
  const { showSuccess, showWarning, showError, showConfirm } = useNotification()
  const [providers, setProviders] = useState([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState(null)
  const [hsmStatus, setHsmStatus] = useState(null)
  const [detail, setDetail] = useState(null)
  const [keys, setKeys] = useState([])
  // The open provider and its section live in the URL (`item`, `section`)
  const hsmDock = useDockSelection(providers, { ready: !loading && !loadError, sections: HSM_SECTIONS })
  const openId = hsmDock.selected?.id ?? null
  const { section, setSection } = hsmDock
  const [modal, setModal] = useState(null)
  const [testing, setTesting] = useState(false)
  const [syncingId, setSyncingId] = useState(null)
  const syncingRef = useRef(false)
  const [state, setState] = usePersistedState('ucm-hsm-state', '')
  const [type, setType] = usePersistedState('ucm-hsm-type', '')
  const [query, setQuery] = useState('')

  const loadData = async () => {
    setLoadError(null)
    try {
      const response = await hsmService.getProviders()
      setProviders(response.data || [])
    } catch (error) {
      setLoadError(error)
      showError(t('messages.errors.loadFailed.hsmProviders'))
    } finally {
      setLoading(false)
    }
  }
  const loadKeys = async (providerId) => {
    try {
      const response = await hsmService.getKeys(providerId)
      setKeys(response.data || [])
    } catch { /* the keys tab says none were read */ }
  }

  useEffect(() => {
    loadData()
    hsmService.getStatus().then((r) => setHsmStatus(r.data)).catch(() => { /* HSM may not be configured */ })
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const listed = providers.find((p) => p.id === openId) || null
  const open = listed ? { ...listed, ...(detail?.id === openId ? detail : {}) } : null
  useEffect(() => {
    setKeys([])
    if (openId == null) return undefined
    loadKeys(openId)
    // The list leaves the configuration out: the Config tab reads the provider's own answer
    let live = true
    Promise.resolve().then(() => hsmService.getProvider(openId))
      .then((res) => { if (live && res?.data) setDetail(res.data) }, () => { /* the listed fields stay */ })
    return () => { live = false }
  }, [openId])

  const openProvider = (p) => {
    if (p.id !== openId) setDetail(null)
    hsmDock.select(p)
  }

  const handleEdit = async (provider) => {
    try {
      // The list leaves the config out: the form needs the full provider to show its type's fields
      const response = await hsmService.getProvider(provider.id)
      setModal({ kind: 'provider', provider: response.data })
    } catch (error) {
      showError(error.message || t('messages.errors.loadFailed.hsmProviders'))
    }
  }

  const handleDelete = async (provider) => {
    const confirmed = await askDeletion(showConfirm, t, 'hsmProvider', provider.name)
    if (!confirmed) return
    try {
      await hsmService.deleteProvider(provider.id)
      showSuccess(t('messages.success.delete.provider'))
      hsmDock.select(null)
      loadData()
    } catch (error) {
      showError(error.message || t('messages.errors.deleteFailed.provider'))
    }
  }

  // An attempt changes the provider's state, whether it passes or fails
  const reload = async (provider) => {
    loadData()
    const fresh = await hsmService.getProvider(provider.id).catch(() => null)
    if (fresh?.data) setDetail((shown) => (shown && shown.id !== provider.id ? shown : fresh.data))
  }

  const attempt = async (provider, call) => {
    setTesting(true)
    try {
      const response = await call(provider.id)
      showSuccess(response.data?.message || t('messages.success.hsm.connectionOk'))
    } catch (error) {
      const reason = error?.data?.details?.reason
      showError(CAUSES.includes(reason) ? t(`hsm.failure.${reason}`) : error.message || t('messages.errors.hsm.testFailed'))
    } finally {
      await reload(provider)
      setTesting(false)
    }
  }
  const handleTest = (provider) => attempt(provider, hsmService.testProvider)

  const handleRetry = async (provider) => {
    const confirmed = await showConfirm(t('hsm.retryConfirm'), {
      title: t('hsm.retryTitle', { name: provider.name }), confirmText: t('hsm.retryOnce'), variant: 'danger',
    })
    if (confirmed) await attempt(provider, hsmService.retryProvider)
  }

  // One sync at a time: two at once race on the keys' unique constraint
  const handleSyncKeys = async (provider) => {
    if (syncingRef.current) return
    syncingRef.current = true
    setSyncingId(provider.id)
    try {
      const response = await hsmService.syncKeys(provider.id)
      const { text, notable } = syncKeysMessage(t, response.data || {})
      ;(notable ? showWarning : showSuccess)(text)
      if (openId === provider.id) loadKeys(provider.id)
    } catch (error) {
      showError(error.message || t('messages.errors.hsm.syncFailed'))
    } finally {
      reload(provider)
      syncingRef.current = false
      setSyncingId(null)
    }
  }

  const handleSave = async (formData) => {
    const editing = modal?.provider
    try {
      if (editing) {
        await hsmService.updateProvider(editing.id, formData)
        showSuccess(t('messages.success.update.provider'))
        setDetail(null)
        // The list leaves the configuration out: the provider open in the dock is read again
        if (editing.id === openId) {
          hsmService.getProvider(editing.id)
            .then((res) => { if (res?.data) setDetail(res.data) }, () => { /* the listed fields stay */ })
        }
      } else {
        await hsmService.createProvider(formData)
        showSuccess(t('messages.success.create.provider'))
      }
      setModal(null)
      loadData()
    } catch (error) {
      showError(error.message || t('messages.errors.createFailed.provider'))
    }
  }

  const handleGenerateKey = async (keyData) => {
    try {
      await hsmService.addKey(openId, keyData)
      showSuccess(t('messages.success.create.key'))
      setModal(null)
      loadKeys(openId)
    } catch (error) {
      showError(error.message || t('messages.errors.createFailed.generic'))
    }
  }

  const handleDeleteKey = async (key) => {
    const confirmed = await askDeletion(showConfirm, t, 'hsmKey', key.label)
    if (!confirmed) return
    try {
      await hsmService.deleteKey(key.id)
      showSuccess(t('messages.success.delete.key'))
      loadKeys(openId)
    } catch (error) {
      showError(error.message || t('messages.errors.deleteFailed.key'))
    }
  }

  const stateLabel = (p) => t(`hsm.states.${stateOf(p)}`)
  const pill = (p) => <Pill label={stateLabel(p)} tone={STATES[stateOf(p)]} />
  const checked = (p) => dateTimeOf(p.last_tested_at, locale) || t('hsm.never')
  // Never reached, zero would claim that the HSM is empty
  const unread = (p) => stateOf(p) !== 'connected' && !p.key_count
  const keyCount = (p) => (unread(p) ? t('hsm.keysUnread') : t('hsm.keyCount', { count: p.key_count || 0 }))

  const searched = useMemo(() => {
    const q = query.trim().toLowerCase()
    return providers.filter((p) => (!type || p.provider_type === type)
      && (!q || [p.name, p.provider_type, typeLabel(p)].some((v) => String(v || '').toLowerCase().includes(q))))
  }, [providers, type, query])
  const present = Object.keys(STATES).filter((s) => providers.some((p) => stateOf(p) === s))
  const active = present.includes(state) ? state : ''
  const rows = searched.filter((p) => !active || stateOf(p) === active)
  const sortParam = useSortParam(BY_NAME, SORT_KEYS)
  const list = useClientList(rows, {
    sortParam,
    resetKey: `${query}|${type}|${active}`,
    sorts: {
      name: (p) => p.name, type: typeLabel, keys: (p) => p.key_count || 0,
      checked: (p) => (p.last_tested_at ? Date.parse(p.last_tested_at) : null), state: (p) => Object.keys(STATES).indexOf(stateOf(p)),
    },
  })
  const views = [
    { id: '', label: t('common.all'), count: providers.length },
    ...present.map((s) => ({ id: s, label: t(`hsm.states.${s}`), count: providers.filter((p) => stateOf(p) === s).length })),
  ]
  const narrowed = Boolean(query.trim() || type || active)
  const usesLocalPkcs11 = providers.some((p) => (p.provider_type || p.type) === 'pkcs11')
  const create = canWrite('hsm') ? { label: t('hsm.newProvider'), icon: 'plus', onClick: () => setModal({ kind: 'provider', provider: null }), primary: true } : undefined

  const noKeys = !open || !unread(open) ? 'hsm.noKeysInHsm' : open.suspended ? 'hsm.keysSuspendedHint' : 'hsm.keysUnreadHint'
  const dock = open && (
    <Dock label={t('atelier.detailOf', { name: t('shell.moduleLabel.hsm') })} tabsLabel={t('atelier.openItem')} activeKey={open.id}
      tabs={[{ key: open.id, title: open.name, icon: 'chip' }]} onClose={() => hsmDock.select(null)}>
      <DockBody icon="chip" title={open.name} badge={pill(open)} section={section} onSection={setSection}
        sectionsLabel={t('atelier.sectionsOf', { name: open.name })}
        sections={[['overview', t('atelier.overview')], ['keys', t('hsm.hsmKeys')], ['config', t('common.config')]]}
        actions={<>
          {/* A suspended module is asked nothing until someone chooses to spend an attempt */}
          {open.suspended ? canWrite('hsm') && (
            <Btn icon="refresh" id="hsm-retry" write disabled={testing || undefined} onClick={() => handleRetry(open)}>{testing ? t('common.testing') : t('hsm.retry')}</Btn>
          ) : (
            <Btn icon="refresh" id="hsm-test" disabled={testing || undefined} onClick={() => handleTest(open)}>{testing ? t('common.testing') : t('common.test')}</Btn>
          )}
          {canWrite('hsm') && !open.suspended && (
            <Btn icon="key" id="hsm-sync" write disabled={syncingId !== null || undefined} onClick={() => handleSyncKeys(open)}>
              {syncingId === open.id ? t('hsm.syncingKeys') : t('common.syncKeys')}
            </Btn>
          )}
          <ActionMenu label={t('inspector.moreActions', { name: open.name })} name={open.name} items={[
            canWrite('hsm') && { id: 'edit', icon: 'edit', label: t('common.edit'), write: true, onClick: () => handleEdit(open) },
            canDelete('hsm') && { id: 'delete', icon: 'trash', label: t('hsm.deleteProvider'), danger: true, write: true, onClick: () => handleDelete(open) },
          ]} />
        </>}>
        {section === 'overview' && (
          <div className="module-detail">
            <FailureNotice provider={open} locale={locale} />
            <Section title={t('atelier.properties')}>
              <Facts items={[
                [t('hsm.columns.type'), typeLabel(open)], [t('hsm.columns.keys'), keyCount(open)],
                fact(t('hsm.columns.checked'), dateTimeOf(open.last_tested_at, locale), { absent: t('hsm.never') }),
                [t('atelier.state'), pill(open)],
                fact(t('hsm.certification.label'), open.certification && t(`hsm.certification.values.${open.certification}`, open.certification), { absent: t('hsm.certification.notDeclared') }),
              ]} />
            </Section>
            <Section title={t('atelier.summary')}>
              <p className="summary">{keys.length ? t('hsm.summaryKeys', { names: keys.map((k) => k.label).join(', ') }) : t(noKeys)}</p>
            </Section>
            <ModuleSection provider={open} fips={fips} />
          </div>
        )}
        {section === 'keys' && (
          <div className="module-detail">
            <Section title={t('hsm.keysInHsm', { count: keys.length })}>
              <RecordList empty={t(noKeys)}>
                {keys.map((k) => (
                  <RecordRow key={k.id} title={k.label} meta={[k.algorithm || k.key_type, k.purpose].filter(Boolean).join(' · ')}
                    action={canDelete('hsm') && (
                      <Btn icon="trash" write aria-label={t('hsm.deleteKey', { name: k.label })} onClick={() => handleDeleteKey(k)}>{t('common.delete')}</Btn>
                    )} />
                ))}
              </RecordList>
              {canWrite('hsm') && !open.suspended && <div className="copy-url"><Btn icon="plus" id="hsm-generate" write onClick={() => setModal({ kind: 'key' })}>{t('common.generate')}</Btn></div>}
            </Section>
          </div>
        )}
        {section === 'config' && <ProviderConfig provider={open} />}
      </DockBody>
    </Dock>
  )

  return (
    <Zone dock={dock} after={<>
      {modal?.kind === 'provider' && <ProviderModal provider={modal.provider} hsmStatus={hsmStatus} onSave={handleSave} onClose={() => setModal(null)} />}
      {modal?.kind === 'key' && open && <KeyModal provider={open} onSave={handleGenerateKey} onClose={() => setModal(null)} />}
    </>}>
      <PageHead title={t(titleKey('hsm'))}
        actions={create && <Btn tone="primary" icon="plus" id="hsm-new" onClick={create.onClick}>{create.label}</Btn>} />
      {hsmStatus && !hsmStatus.ready && usesLocalPkcs11 && <Pkcs11Notice status={hsmStatus} />}
      <ListView label={t('shell.moduleLabel.hsm')} caption={t('hsm.caption')} icon="chip" list={list} nameSort="name" loading={loading}
        toolbar={(
          <Toolbar>
            <SearchField id="hsm-search" name="q" label={t('common.searchProviders')} placeholder={t('common.searchProviders')} value={query} onChange={setQuery} />
            <FilterChips views={views} active={active} onChange={setState} label={t('hsm.filterByState')} />
            <FilterSelect id="hsm-type" label={t('hsm.filterByType')} value={type} onChange={setType}
              options={[{ value: '', label: t('common.allTypes') }, ...PROVIDER_TYPES.map((x) => ({ value: x.value, label: x.label }))]} />
          </Toolbar>
        )}
        title={(p) => p.name} status={pill} openedId={openId} onOpen={openProvider}
        columns={[
          { id: 'type', label: t('hsm.columns.type'), cell: typeLabel, kind: 'fit', priority: 3, sort: 'type' },
          { id: 'keys', label: t('hsm.columns.keys'), cell: (p) => (unread(p) ? '—' : p.key_count || 0), kind: 'number', priority: 3, sort: 'keys' },
          { id: 'checked', label: t('hsm.columns.checked'), cell: checked, kind: 'fit', priority: 2, labelled: true, sort: 'checked' },
          { status: true, sort: 'state' },
        ]}
        error={loadError && (
          <LoadError id="hsm" title={t('messages.errors.loadFailed.hsmProviders')} onRetry={() => { setLoading(true); loadData() }}
            cause={<LoadCause error={{ status: loadError.status, request: loadError.status && 'GET /api/v2/hsm/providers', message: loadError.message }} />} />
        )}
        empty={narrowed && providers.length ? (
          <NoMatch title={t('table.noResults')} text={t('table.adjustFilters')} resetLabel={t('table.clearFilters')}
            onReset={() => { setQuery(''); setType(''); setState('') }} />
        ) : (
          <EmptyBlock id="hsm" icon="chip" title={t('hsm.noHSM')} text={t('hsm.noHSMDescription')} action={create} />
        )}
        footer={{ range: t('hsm.range', list.counts(providers.length)) }} />
    </Zone>
  )
}
