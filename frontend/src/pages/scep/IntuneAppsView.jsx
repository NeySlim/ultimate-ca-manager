/** The Entra app registrations that let UCM check the challenges Intune gives: list, detail and form. */
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ActionMenu, Btn, Dock, DockBody, EmptyBlock, Facts, ListView, Pill, Section, useClientList, useSortParam } from '../../components/atelier'
import { copyRow } from '../../components/atelier/facts'
import { useDockId } from '../../components/atelier/useDockParam'
import { useNotification } from '../../contexts'
import { usePermission } from '../../hooks'
import { extractData } from '../../lib/utils'
import { scepService } from '../../services'
import { dateTimeOf } from '../admin/adminDates'
import { SlotDock } from '../protocols/dockSlot'
import { useServiceActions } from '../protocols/useServiceActions'
import IntuneAppForm from './IntuneAppForm'

const NONE = []
const BY_NAME = { key: 'name', asc: true }
const SORT_KEYS = ['name', 'tenant', 'client', 'test', 'state']

export default function IntuneAppsView({ creating, onCreating, onTotal }) {
  const { t, i18n } = useTranslation()
  const locale = i18n?.language || 'en'
  const { showError } = useNotification()
  const { hasPermission } = usePermission()
  const canEdit = hasPermission('write:scep')
  const [apps, setApps] = useState(null)
  const [editing, setEditing] = useState(null)
  const { openId, setOpenId } = useDockId()
  const load = useCallback(() => scepService.getIntuneApps().then((res) => setApps(extractData(res) || NONE)).catch((error) => {
    setApps((held) => held || NONE)
    showError(error.message || t('messages.errors.loadFailed.scep'))
  }), []) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { load() }, [load])
  useEffect(() => { if (apps) onTotal?.(apps.length) }, [apps, onTotal])
  const { run, confirmed } = useServiceActions(load)
  const list = useClientList(apps || NONE, {
    sortParam: useSortParam(BY_NAME, SORT_KEYS),
    sorts: {
      name: (a) => a.name, tenant: (a) => a.tenant_id, client: (a) => a.client_id,
      test: (a) => (a.last_test_at ? Date.parse(a.last_test_at) : null), state: (a) => a.profile_count || 0,
    },
  })
  const app = apps?.find((a) => a.id === openId)
  const remove = async () => {
    if (!await confirmed(t('scep.intuneAppDeleteConfirm', { name: app.name }), t('common.confirmDelete'))) return
    if (await run(() => scepService.deleteIntuneApp(app.id), 'scep.intuneAppDeleted', 'messages.errors.deleteFailed.generic')) setOpenId(null)
  }
  const closeForm = () => { setEditing(null); onCreating(false) }

  return (
    <>
      <ListView label={t('scep.intuneApps')} caption={t('scep.intuneCaption')} icon="server" list={list} nameSort="name" loading={!apps} blank={apps?.length === 0}
        title={(a) => a.name} openedId={openId} onOpen={(a) => setOpenId(a.id)}
        status={(a) => <Pill label={a.profile_count > 0 ? t('scep.intuneAppUsedBy', { count: a.profile_count }) : t('scep.intuneAppNotUsed')} tone={a.profile_count > 0 ? 'good' : 'muted'} />}
        columns={[
          // Two identifiers of Microsoft Entra: they fold first, their whole value in their title
          { id: 'tenant', label: t('scep.intuneTenantId'), cell: (a) => <span className="mono">{a.tenant_id}</span>, kind: 'text', priority: 4, title: (a) => a.tenant_id, sort: 'tenant' },
          { id: 'client', label: t('scep.intuneClientId'), cell: (a) => <span className="mono">{a.client_id}</span>, kind: 'text', priority: 4, title: (a) => a.client_id, sort: 'client' },
          { id: 'test', label: t('scep.columns.lastTest'), labelFull: t('scep.intuneAppLastTest'), kind: 'fit', priority: 3, labelled: true, sort: 'test',
            cell: (a) => (a.last_test_at ? dateTimeOf(a.last_test_at, locale) : t('scep.intuneAppNeverTested')) },
          { status: true, sort: 'state' },
        ]}
        empty={<EmptyBlock id="scep-intune" icon="server" title={t('scep.noIntuneApps')} text={t('scep.noIntuneAppsDesc')}
          action={canEdit ? { label: t('scep.newIntuneApp'), icon: 'plus', primary: true, onClick: () => onCreating(true) } : undefined} />}
        footer={{ range: t('scep.intuneRange', list.counts((apps || NONE).length)) }} />
      <SlotDock>
        {app && (
          <Dock label={t('atelier.detailOf', { name: t('scep.intuneApps') })} tabsLabel={t('atelier.openItem')} activeKey={app.id}
            tabs={[{ key: app.id, title: app.name, icon: 'server' }]} onClose={() => setOpenId(null)}>
            <DockBody icon="server" title={app.name} section="app" onSection={() => {}}
              sectionsLabel={t('atelier.sectionsOf', { name: app.name })} sections={[['app', t('atelier.overview')]]}
              actions={canEdit && <>
                <Btn icon="edit" id="scep-app-edit" write onClick={() => setEditing(app)}>{t('common.edit')}</Btn>
                <ActionMenu label={t('inspector.moreActions', { name: app.name })} name={app.name} items={[
                  { id: 'delete', icon: 'trash', label: t('common.delete'), danger: true, write: true, onClick: remove },
                ]} />
              </>}>
              <div className="module-detail">
                <Section title={t('atelier.properties')}>
                  <Facts items={[
                    copyRow(t('scep.intuneTenantId'), app.tenant_id, undefined, { long: true }),
                    copyRow(t('scep.intuneClientId'), app.client_id, undefined, { long: true }),
                    app.last_test_at
                      ? { label: t('scep.intuneAppLastTest'), value: dateTimeOf(app.last_test_at, locale), sub: app.last_test_result || undefined }
                      : { label: t('scep.intuneAppLastTest'), absent: t('scep.intuneAppNeverTested') },
                    app.profile_names?.length
                      ? { label: t('scep.profiles'), value: app.profile_names.join(', '), long: app.profile_names.length > 2 }
                      : { label: t('scep.profiles'), absent: t('scep.intuneAppNotUsed') },
                  ]} />
                </Section>
              </div>
            </DockBody>
          </Dock>
        )}
      </SlotDock>
      {(creating || editing) && <IntuneAppForm app={editing} onClose={closeForm} onSaved={(o) => { if (!o?.keepOpen) closeForm(); load() }} />}
    </>
  )
}
