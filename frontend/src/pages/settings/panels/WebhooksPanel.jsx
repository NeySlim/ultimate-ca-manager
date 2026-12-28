import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { casService, settingsService } from '../../../services'
import { useNotification } from '../../../contexts'
import { useInFlight } from '../../../hooks/useInFlight'
import { reportSilentFailure } from '../../../lib/silentFailure'
import { ConfirmModal, Modal } from '../../../components/atelier/Form'
import WebhookForm from '../WebhookForm'
import WebhooksSection from '../WebhooksSection'

export default function WebhooksPanel({ hasPermission }) {
  const { t } = useTranslation()
  const { showSuccess, showError } = useNotification()
  const [webhooks, setWebhooks] = useState([])
  const [cas, setCas] = useState(null)
  const [loading, setLoading] = useState(true)
  const [testing, setTesting] = useState(null)
  const [editing, setEditing] = useState(null) // a webhook, or {} for a new one
  const [removing, setRemoving] = useState(null)
  const [deleting, runDelete] = useInFlight()

  const load = useCallback(async () => {
    try {
      setWebhooks((await settingsService.getWebhooks()).data || [])
    } catch (error) { reportSilentFailure('loadWebhooks', error) } finally { setLoading(false) }
  }, [])
  useEffect(() => { load() }, [load])
  useEffect(() => { casService.getAll().then((r) => setCas(r.data || [])).catch((error) => reportSilentFailure('loadCAs', error)) }, [])

  const save = async (data) => {
    try {
      if (editing.id) await settingsService.updateWebhook(editing.id, data)
      else await settingsService.createWebhook(data)
      showSuccess(t(editing.id ? 'webhooks.updateSuccess' : 'webhooks.createSuccess'))
      setEditing(null)
      load()
    } catch (error) {
      if (error.data?.details?.field === 'payload_template') return { payload_template: error.message }
      showError(error.message || t('webhooks.saveFailed'))
    }
    return undefined
  }
  const remove = () => runDelete(async () => {
    try {
      await settingsService.deleteWebhook(removing.id)
      showSuccess(t('webhooks.deleteSuccess'))
      load()
    } catch (error) { showError(error?.message || t('webhooks.deleteFailed')) } finally { setRemoving(null) }
  })
  const toggle = async (webhook) => {
    try {
      await settingsService.toggleWebhook(webhook.id)
      showSuccess(t('webhooks.toggleSuccess', { action: t(webhook.enabled ? 'common.disabled' : 'common.enabled').toLowerCase() }))
      load()
    } catch (error) { showError(error?.message || t('webhooks.toggleFailed')) }
  }
  const test = async (webhook) => {
    setTesting(webhook.id)
    try {
      await settingsService.testWebhook(webhook.id)
      showSuccess(t('webhooks.testSuccess'))
    } catch (error) { showError(error.message || t('webhooks.testFailed')) } finally { setTesting(null) }
  }

  return (
    <>
      <WebhooksSection webhooks={webhooks} cas={cas} webhooksLoading={loading} webhookTesting={testing} handleWebhookCreate={() => setEditing({})}
        handleWebhookEdit={setEditing} handleWebhookToggle={toggle} handleWebhookTest={test} setWebhookConfirmDelete={setRemoving} hasPermission={hasPermission} />
      <Modal open={Boolean(editing)} onClose={() => setEditing(null)} title={editing?.id ? t('webhooks.editWebhook') : t('webhooks.addWebhook')} size="lg">
        <WebhookForm webhook={editing?.id ? editing : null} cas={cas} onSave={save} onCancel={() => setEditing(null)} />
      </Modal>
      <ConfirmModal open={Boolean(removing)} onClose={() => setRemoving(null)} onConfirm={remove} title={t('webhooks.deleteTitle')}
        message={t('webhooks.deleteConfirm', { name: removing?.name })} confirmLabel={t('common.delete')} variant="danger" loading={deleting} />
    </>
  )
}
