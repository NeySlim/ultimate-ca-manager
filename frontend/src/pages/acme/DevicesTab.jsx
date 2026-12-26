/**
 * Devices allowed to enroll by ACME device attestation (#515): the settings of their certificates, the
 * list paged by the server, and the dock of one device with its certificates still valid. Removing a
 * device revokes nothing unless the operator ticks it.
 */
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { ActionMenu, Btn, FilterChips, IconBtn, Pill, ListView, Toolbar, SearchField, Dock, DockBody, Section, Facts, EmptyBlock, NoMatch, useSortParam } from '../../components/atelier'
import { useDockSelection, asId } from '../../components/atelier/useDockParam'
import { Modal } from '../../components/atelier/Form'
import { copyRow, fact } from '../../components/atelier/facts'
import { acmeService } from '../../services'
import { useNotification } from '../../contexts'
import { dateOf, dateTimeOf } from '../admin/adminDates'
import { SlotDock } from '../protocols/dockSlot'
import DeviceSettings from './DeviceSettings'
import DeviceForm from './DeviceForm'
import DeviceImport from './DeviceImport'
import DeviceRemoval from './DeviceRemoval'

const PER_PAGE = 50
// Paged by the server, so sorted by it: its keys, the newest device first
const NEWEST = { key: 'created_at', asc: false }
const SORT_KEYS = ['name', 'identifier', 'created_at', 'last_issued_at', 'enabled']
const EMPTY = { page: 1, per_page: PER_PAGE, total: 0 }

export default function DevicesTab({ cas, profileNames = [], canWrite, canDelete, creating = false, onCreating, onTotal }) {
  const { t, i18n } = useTranslation()
  const locale = i18n?.language || 'en'
  const { showError, showSuccess } = useNotification()
  const [items, setItems] = useState([])
  const [meta, setMeta] = useState(EMPTY)
  const [page, setPage] = useState(1)
  const [state, setState] = useState('')
  const [query, setQuery] = useState('')
  // What the box shows, then the term sent once the typing pauses
  const [search, setSearch] = useState('')
  useEffect(() => {
    const timer = setTimeout(() => setSearch(query.trim()), 300)
    return () => clearTimeout(timer)
  }, [query])
  const [loading, setLoading] = useState(true)
  const [editing, setEditing] = useState(null) // a device, or {} for a new one
  const [importing, setImporting] = useState(false)
  const [removing, setRemoving] = useState(null)
  const { sort, onSort } = useSortParam(NEWEST, SORT_KEYS)
  // Another sort, filter or search goes back to page one
  const mark = `${sort.key}:${sort.asc}:${state}:${search}`
  const [marked, setMarked] = useState(mark)
  if (marked !== mark) { setMarked(mark); setPage(1) }

  // The open device lives in the URL (`item`); its certificates are read with it
  const loadDevice = useCallback((id) => acmeService.getDevice(asId(id)).then((res) => res?.data), [])
  const sel = useDockSelection(items, { ready: !loading, load: loadDevice })
  const opened = sel.selected
  const [detail, setDetail] = useState(null)
  const openedId = opened?.id
  const readDetail = useCallback(() => {
    if (!openedId) return undefined
    let stale = false
    acmeService.getDevice(openedId).then((res) => { if (!stale) setDetail(res?.data) }).catch(() => {})
    return () => { stale = true }
  }, [openedId])
  useEffect(() => readDetail(), [readDetail])
  const device = detail?.id === openedId ? detail : opened

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const { data } = await acmeService.getDevices({
        page, per_page: PER_PAGE, search: search || undefined, enabled: state || undefined,
        sort_by: sort.key, sort_order: sort.asc ? 'asc' : 'desc',
      })
      const next = data?.meta || EMPTY
      setMeta(next)
      // Unfiltered, the total is the view's: the page head and the tab say it
      if (!search && !state) onTotal?.(next.total)
      const last = Math.max(1, Math.ceil(next.total / next.per_page))
      if (page > last) setPage(last)
      else setItems(data?.items || [])
    } catch (error) {
      showError(error.message || t('acme.devices.loadFailed'))
    } finally {
      setLoading(false)
    }
  }, [page, search, state, sort.key, sort.asc]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { load() }, [load])

  const changed = () => { load(); readDetail() }
  const toggle = async (d) => {
    try {
      await acmeService.updateDevice(d.id, { enabled: !d.enabled })
      showSuccess(t(d.enabled ? 'acme.devices.disabledDone' : 'acme.devices.enabledDone', { name: d.name }))
      changed()
    } catch (error) {
      showError(error.message || t('acme.devices.saveFailed'))
    }
  }

  const pill = (d) => <Pill label={t(d.enabled ? 'acme.devices.authorized' : 'acme.devices.disabled')} tone={d.enabled ? 'good' : 'muted'} />
  const pages = Math.max(1, Math.ceil((meta.total || 0) / (meta.per_page || PER_PAGE)))
  const certs = device?.valid_certificates
  const filtered = Boolean(query || state)
  // The head's button and the empty block open the same form
  const form = editing || (creating ? {} : null)
  const closeForm = () => { setEditing(null); onCreating?.(false) }

  const dock = device && (
    <Dock label={t('atelier.detailOf', { name: t('acme.views.devices') })} tabsLabel={t('atelier.openItem')} activeKey={device.id}
      tabs={[{ key: device.id, title: device.name, icon: 'monitor' }]} onClose={() => sel.select(null)}>
      <DockBody icon="monitor" title={device.name} badge={pill(device)} section="device" onSection={() => {}}
        sectionsLabel={t('atelier.sectionsOf', { name: device.name })} sections={[['device', t('atelier.overview')]]}
        actions={<>
          {canWrite && <Btn icon="edit" write id="acme-device-edit" onClick={() => setEditing(device)}>{t('common.edit')}</Btn>}
          <ActionMenu label={t('inspector.moreActions', { name: device.name })} name={device.name} items={[
            canWrite && { id: 'toggle', icon: device.enabled ? 'pause' : 'play', label: t(device.enabled ? 'common.disable' : 'common.enable'), write: true, onClick: () => toggle(device) },
            canDelete && { id: 'remove', icon: 'trash', label: t('acme.devices.remove'), danger: true, write: true, onClick: () => setRemoving(device) },
          ]} />
        </>}>
        <div className="module-detail">
          <Section title={t('atelier.properties')}>
            <Facts items={[
              copyRow(t('acme.devices.identifier'), device.identifier, undefined, { long: true }),
              [t('acme.devices.name'), device.name],
              [t('atelier.state'), pill(device)],
              device.san_dns.length > 0 && { label: t('acme.devices.sanDns'), value: device.san_dns.join(', '), long: true },
              device.san_email.length > 0 && { label: t('acme.devices.sanEmail'), value: device.san_email.join(', '), long: true },
              fact(t('acme.devices.lastIssued'), dateTimeOf(device.last_issued_at, locale)),
              fact(t('common.created'), dateTimeOf(device.created_at, locale)),
              fact(t('common.createdBy'), device.created_by),
            ]} />
          </Section>
          <Section title={t('acme.devices.validCertificates')}>
            {certs?.length ? (
              <Facts items={certs.map((c) => ({
                label: t('acme.devices.validUntil', { date: dateOf(c.valid_to, locale) }), long: true,
                value: <Link className="text-link mono" to={`/certificates?item=${c.id}`}>{c.serial_number}</Link>,
              }))} />
            ) : certs && <p className="summary muted">{t('acme.devices.noValidCertificate')}</p>}
          </Section>
        </div>
      </DockBody>
    </Dock>
  )

  return (
    <>
      <DeviceSettings cas={cas} profileNames={profileNames} canWrite={canWrite} />
      <ListView label={t('acme.views.devices')} caption={t('acme.devices.caption')} icon="monitor" rows={items} loading={loading}
        blank={!loading && !filtered && !search && !meta.total}
        toolbar={(
          <Toolbar>
            <SearchField id="acme-device-search" name="q" label={t('acme.devices.search')} placeholder={t('acme.devices.search')} value={query} onChange={setQuery} />
            <FilterChips label={t('acme.filterByState')} active={state} onChange={setState} views={[
              { id: '', label: t('common.all') }, { id: 'true', label: t('acme.devices.authorized'), count: meta.states?.enabled },
              { id: 'false', label: t('acme.devices.disabled'), count: meta.states?.disabled },
            ]} />
            {canWrite && <Btn icon="upload" write id="acme-device-import" onClick={() => setImporting(true)}>{t('acme.devices.import')}</Btn>}
            <IconBtn icon="refresh" label={t('common.refresh')} onClick={load} />
          </Toolbar>
        )}
        title={(d) => d.name} status={pill} openedId={openedId} onOpen={sel.select} nameSort="name" sort={sort} onSort={onSort}
        columns={[
          { id: 'identifier', label: t('acme.devices.identifier'), cell: (d) => <span className="mono">{d.identifier}</span>, kind: 'text', priority: 4, title: (d) => d.identifier, sort: 'identifier' },
          { id: 'issued', label: t('acme.devices.lastIssued'), cell: (d) => dateOf(d.last_issued_at, locale) || '—', kind: 'fit', priority: 3, labelled: true, sort: 'last_issued_at' },
          { id: 'created', label: t('common.created'), labelFull: t('table.fullCreated'), cell: (d) => dateOf(d.created_at, locale) || '—', kind: 'fit', priority: 2, labelled: true, sort: 'created_at' },
          { status: true, sort: 'enabled' },
        ]}
        rowActions={canDelete ? () => [{ icon: 'trash', label: t('acme.devices.remove'), danger: true, onClick: setRemoving, write: true }] : undefined}
        empty={filtered ? (
          <NoMatch title={t('table.noResults')} text={t('table.adjustFilters')} resetLabel={t('table.clearFilters')} onReset={() => { setQuery(''); setState('') }} />
        ) : (
          <EmptyBlock id="acme-devices" icon="monitor" title={t('acme.devices.empty')} text={t('acme.devices.emptyDesc')}
            action={canWrite ? [{ label: t('acme.devices.add'), icon: 'plus', onClick: () => setEditing({}), primary: true },
              { label: t('acme.devices.import'), icon: 'upload', onClick: () => setImporting(true), write: true }] : undefined} />
        )}
        footer={{
          range: t('acme.devices.totalCount', { count: meta.total }),
          pagination: meta.total > PER_PAGE ? { page, pages, perPage: PER_PAGE, sizes: [PER_PAGE], onPage: setPage } : undefined,
        }} />
      <SlotDock>{dock}</SlotDock>

      <Modal open={!!form} onClose={closeForm} title={t(editing?.id ? 'acme.devices.editTitle' : 'acme.devices.addTitle')} testId="acme-device-dialog">
        {form && <DeviceForm device={form.id ? form : null} onClose={closeForm} onSaved={() => { closeForm(); changed() }} />}
      </Modal>
      <Modal open={importing} onClose={() => setImporting(false)} title={t('acme.devices.importTitle')} testId="acme-device-import-dialog">
        {importing && <DeviceImport onClose={() => setImporting(false)} onImported={load} />}
      </Modal>
      <Modal open={!!removing} onClose={() => setRemoving(null)} title={t('acme.devices.removeTitle')} testId="acme-device-remove-dialog">
        {removing && (
          <DeviceRemoval device={removing} onClose={() => setRemoving(null)}
            onRemoved={() => { if (openedId === removing.id) sel.select(null); setRemoving(null); load() }} />
        )}
      </Modal>
    </>
  )
}
