import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { mscaService } from '../../../services'
import { useNotification } from '../../../contexts'
import { useInFlight } from '../../../hooks/useInFlight'
import { reportSilentFailure } from '../../../lib/silentFailure'
import { ConfirmModal, Modal } from '../../../components/atelier/Form'
import MscaCaControlModal from '../../../components/MscaCaControlModal'
import MscaConnectionForm from '../MscaConnectionForm'
import MicrosoftCASection from '../MicrosoftCASection'

export default function MicrosoftCAPanel({ hasPermission }) {
  const { t } = useTranslation()
  const { showSuccess, showError, showWarning } = useNotification()
  const [connections, setConnections] = useState([])
  const [loading, setLoading] = useState(true)
  const [editing, setEditing] = useState(null) // a connection, or {} for a new one
  const [removing, setRemoving] = useState(null)
  const [controlled, setControlled] = useState(null)
  const [busy, run] = useInFlight()

  const load = useCallback(async () => {
    try {
      setConnections((await mscaService.getAll()).data || [])
    } catch (error) { reportSilentFailure('loadMscaConnections', error) } finally { setLoading(false) }
  }, [])
  useEffect(() => { load() }, [load])

  // One operation at a time; `work` answers false when the list has nothing new to show
  const act = (work, failKey) => run(async () => {
    try {
      if (await work() !== false) load()
    } catch (error) { showError(error.message || t(failKey)) }
  })
  const save = (data) => act(async () => {
    if (editing.id) await mscaService.update(editing.id, data)
    else await mscaService.create(data)
    showSuccess(t(editing.id ? 'messages.success.update.settings' : 'messages.success.create.mscaConnection'))
    setEditing(null)
  }, 'messages.errors.updateFailed.settings')
  const remove = () => act(async () => {
    await mscaService.delete(removing.id)
    showSuccess(t('messages.success.delete.mscaConnection'))
    setRemoving(null)
  }, 'common.error')
  const toggle = (conn) => act(() => mscaService.update(conn.id, { enabled: !conn.enabled }), 'common.error')
  const test = (conn) => act(async () => {
    const { data = {} } = await mscaService.test(conn.id)
    if (!data.success) throw new Error(data.error || t('msca.testFailed'))
    if (data.warning) showWarning(t(`msca.warnings.${data.warning}`))
    else showSuccess(t('msca.testSuccessWithTemplates', { count: data.templates?.length || 0 }))
  }, 'msca.testFailed')
  const syncCrl = (conn) => act(async () => {
    const { data } = await mscaService.syncCrl(conn.id)
    showSuccess(t('msca.crlSyncResult', { revoked: data?.revoked ?? 0, checked: data?.checked ?? 0 }))
  }, 'msca.crlSyncFailed')
  const publishCrl = (conn) => act(async () => {
    await mscaService.publishCrl(conn.id)
    showSuccess(t('msca.publishCrlSuccess'))
    return false
  }, 'msca.publishCrlFailed')
  const syncInventory = (conn) => act(async () => {
    const { data } = await mscaService.inventorySync(conn.id)
    showSuccess(t('msca.inventorySyncResult', { imported: data?.imported ?? 0, completed: data?.completed ?? 0, skipped: data?.skipped ?? 0 }))
  }, 'msca.inventorySyncFailed')

  return (
    <>
      <MicrosoftCASection mscaConnections={connections} mscaLoading={loading} mscaTesting={busy} hasPermission={hasPermission}
        handleMscaCreate={() => setEditing({})} handleMscaEdit={setEditing} handleMscaToggle={toggle} handleMscaTest={test} handleMscaSyncCrl={syncCrl}
        handleMscaPublishCrl={publishCrl} handleMscaInventorySync={syncInventory} handleMscaCaControl={setControlled} setMscaConfirmDelete={setRemoving} />
      <Modal open={Boolean(editing)} onClose={() => setEditing(null)} title={t(editing?.id ? 'msca.editConnection' : 'msca.addConnection')} size="lg">
        <MscaConnectionForm connection={editing?.id ? editing : null} onSave={save} onCancel={() => setEditing(null)}
          canReadFile={hasPermission('write:certificates')} />
      </Modal>
      <ConfirmModal open={Boolean(removing)} onClose={() => setRemoving(null)} onConfirm={remove} title={t('common.confirmDelete')}
        message={t('msca.deleteConfirm')} confirmLabel={t('common.delete')} variant="danger" loading={busy} />
      <MscaCaControlModal connection={controlled} open={Boolean(controlled)} onClose={() => setControlled(null)} />
    </>
  )
}
