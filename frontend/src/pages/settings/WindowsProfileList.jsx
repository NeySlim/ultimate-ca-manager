import { useState, useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, ListView, Toolbar, SearchField, FilterSelect, EmptyBlock, NoMatch, Pill, useSortParam } from '../../components/atelier'
import { windowsProfilesService } from '../../services'
import { useNotification } from '../../contexts'
import { PROFILE_STATES } from '../../lib/windowsProfile'
import { useSectionLoad } from '../../hooks/useSectionLoad'
import { withLevels } from '../../lib/caSelection'

const DEBOUNCE_MS = 300
const STATE_TONE = { complete: 'good', keytab_missing: 'warn', connector_failing: 'bad', disabled: 'muted' }
// The server pages the profiles: each sortable column's key there; by name, in the address under this list's scope
const SERVER_SORT = { name: 'name', realm: 'realm', state: 'status' }
const BY_NAME = { key: 'name', asc: true }

/**
 * The profiles, one server page at a time: the name or realm search, the CA and the state go to
 * the server, so 150 profiles cost one page. `reloadKey` makes the list read again. Drawn as the
 * mockup's module list: the name opens the profile, the footer pages the server's list. `forest`
 * ({ onClick, disabled, reason }) offers the forest wizard first, Add a profile then secondary.
 */
export default function WindowsProfileList({ cas, canWrite, onEdit, onCreate, reloadKey, forest, onRemoved }) {
  const { t, i18n } = useTranslation()
  const { showSuccess, showError, showConfirm } = useNotification()
  const [rows, setRows] = useState([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [page, setPage] = useState(1)
  const [perPage, setPerPage] = useState(25)
  const [search, setSearch] = useState('')
  const [query, setQuery] = useState('')
  const [ca, setCa] = useState('')
  const [state, setState] = useState('')
  const [version, setVersion] = useState(0)
  const timer = useRef(null)
  const { sort, onSort } = useSortParam(BY_NAME, Object.keys(SERVER_SORT), { scope: 'profiles' })
  // A new order starts from the first page, whether a header or Back set it
  const order = `${sort.key}:${sort.asc}`
  const [orderMark, setOrderMark] = useState(order)
  if (orderMark !== order) { setOrderMark(order); setPage(1) }

  const changeSearch = (value) => {
    setSearch(value)
    clearTimeout(timer.current)
    timer.current = setTimeout(() => { setQuery(value.trim()); setPage(1) }, DEBOUNCE_MS)
  }
  useEffect(() => () => clearTimeout(timer.current), [])
  const track = useSectionLoad()

  useEffect(() => {
    let cancelled = false
    const params = { page, per_page: perPage, sort_by: SERVER_SORT[sort.key], sort_order: sort.asc ? 'asc' : 'desc' }
    if (query) params.q = query
    if (ca) params.ca = ca
    if (state) params.state = state
    setLoading(true)
    track(windowsProfilesService.list(params)
      .then((response) => {
        if (cancelled) return
        setRows(response.data || [])
        setTotal(response.meta?.total ?? (response.data || []).length)
      })
      .catch((error) => { if (!cancelled) showError(error.message || t('messages.errors.loadFailed.generic')) })
      .finally(() => { if (!cancelled) setLoading(false) }))
    return () => { cancelled = true }
  }, [track, page, perPage, query, ca, state, version, reloadKey, showError, t, sort])

  const reload = () => setVersion(v => v + 1)

  const toggle = async (profile) => {
    try {
      await windowsProfilesService.update(profile.id, { enabled: !profile.enabled })
      showSuccess(t('messages.success.update.settings'))
      reload()
    } catch (error) {
      showError(error.message || t('messages.errors.updateFailed.settings'))
    }
  }

  const remove = async (profile) => {
    const ok = await showConfirm(t('xcepWstep.confirmDelete', { name: profile.name }), {
      title: t('xcepWstep.deleteTitle'), confirmText: t('common.delete'), variant: 'danger',
    })
    if (!ok) return
    try {
      await windowsProfilesService.remove(profile.id)
      showSuccess(t('xcepWstep.deleted', { name: profile.name }))
      reload()
      onRemoved?.()
    } catch (error) {
      // The server says why: the default profile, or valid certificates issued through it
      showError(error.message || t('xcepWstep.deleteFailed'))
    }
  }

  // The default is deleted only as the last profile (#511): offered when the unfiltered list holds one
  const lastProfile = !query && !ca && !state && total === 1
  const rowActions = (row) => canWrite ? [
    { icon: row.enabled ? 'pause' : 'play', label: row.enabled ? t('common.disable') : t('common.enable'), write: true, onClick: () => toggle(row) },
    ...(row.is_default && !lastProfile ? [] : [{ icon: 'trash', label: t('common.delete'), danger: true, write: true, onClick: () => remove(row) }]),
  ] : []

  const caOptions = withLevels(t, cas, (cas || []).filter(c => c.refid), (c) => c.descr || c.common_name)
    .map(c => ({ value: c.refid, label: c.levelLabel }))
  const pages = Math.max(1, Math.ceil(total / perPage))
  const number = new Intl.NumberFormat(i18n?.language || undefined)
  const filtered = Boolean(query || ca || state)
  const resetFilters = () => { clearTimeout(timer.current); setSearch(''); setQuery(''); setCa(''); setState(''); setPage(1) }
  const forestWait = forest?.disabled && forest.reason ? 'windows-forest-wait' : undefined
  const forestAction = forest ? {
    label: t('xcepWstep.forestWizard.open'), icon: 'plus', primary: true, onClick: forest.onClick, disabled: forest.disabled,
  } : null
  const profileAction = canWrite ? { label: t('xcepWstep.addProfile'), icon: 'plus', onClick: onCreate, primary: !forest } : null

  return (
    <>
      <ListView label={t('xcepWstep.profilesTitle')} icon="monitor" rows={rows} loading={loading} sort={sort} onSort={onSort} nameSort="name" scrollId="windows-profiles-scroll" cardActions
        title={(row) => row.name} status={(row) => <Pill tone={STATE_TONE[row.state] || 'muted'} label={t(`xcepWstep.state.${row.state}`)} />}
        nameExtra={(row) => (
          <>
            {row.is_default && <> <Pill icon="pin" label={t('xcepWstep.defaultBadge')} /></>}
            {!row.realm && row.is_default && <span className="rl-meta warn">{t('xcepWstep.noRealmKerberosRefused', { name: row.name })}</span>}
          </>
        )}
        onOpen={onEdit}
        toolbar={(
          <Toolbar>
            <SearchField id="windows-profile-search" label={t('common.search')} placeholder={t('xcepWstep.searchPlaceholder')} value={search} onChange={changeSearch} />
            <FilterSelect id="windows-profile-ca" label={t('xcepWstep.issuingCa')} value={ca} onChange={(v) => { setCa(v); setPage(1) }}
              options={[{ value: '', label: t('xcepWstep.allCas') }, ...caOptions]} />
            <FilterSelect id="windows-profile-state" label={t('common.status')} value={state} onChange={(v) => { setState(v); setPage(1) }}
              options={[{ value: '', label: t('common.allStatus') }, ...PROFILE_STATES.map(value => ({ value, label: t(`xcepWstep.state.${value}`) }))]} />
          </Toolbar>
        )}
        columns={[
          { id: 'realm', label: t('xcepWstep.realm'), cell: (row) => (row.realm
            ? <span className="mono">{row.realm}</span>
            : <Pill tone="warn" label={t('xcepWstep.realmUnset')} />), title: (row) => row.realm || undefined, kind: 'text', priority: 2, sort: 'realm' },
          { id: 'ca', label: t('xcepWstep.issuingCa'), cell: (row) => row.issuing_ca_name || '—', kind: 'text', priority: 3 },
          { id: 'connector', label: t('xcepWstep.connector'), cell: (row) => (row.connector_name
            ? <>{row.connector_name}{row.connector_health === 'down' && <> <Pill tone="bad" label={t('adConnector.healthStateDown')} /></>}</>
            : <span className="muted">{t('xcepWstep.noConnector')}</span>), title: (row) => row.connector_name || undefined, kind: 'text', priority: 3 },
          { status: true, sort: 'state' },
        ]}
        rowActions={rowActions}
        empty={filtered ? (
          <NoMatch title={t('common.noResults')} resetLabel={t('table.clearFilters')} onReset={resetFilters} />
        ) : (
          <EmptyBlock id="windows-profiles" icon="monitor" title={t('xcepWstep.noProfiles')} text={t('xcepWstep.noProfilesDesc')}
            action={[forestAction, profileAction].filter(Boolean)} />
        )}
        footer={total > 0 ? {
          range: t('table.range', { start: number.format((page - 1) * perPage + 1), end: number.format(Math.min(page * perPage, total)), total }),
          pagination: { page, pages, perPage, onPage: setPage, onPerPage: (value) => { setPerPage(value); setPage(1) } },
        } : undefined} />
      {/* An empty list without filters offers Add in its empty block, not twice */}
      {canWrite && (loading || filtered || rows.length > 0) && (
        <div className="settings-actions">
          {forestAction && (
            <Btn tone="primary" icon="plus" onClick={forestAction.onClick} disabled={forestAction.disabled} aria-describedby={forestWait}>{forestAction.label}</Btn>
          )}
          <Btn tone={forest ? undefined : 'primary'} icon="plus" onClick={onCreate}>{t('xcepWstep.addProfile')}</Btn>
        </div>
      )}
      {forestWait && <p className="small muted" id={forestWait}>{forest.reason}</p>}
    </>
  )
}
