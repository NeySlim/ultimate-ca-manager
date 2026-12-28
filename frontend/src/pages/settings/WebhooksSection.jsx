import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, EmptyBlock, Pill } from '../../components/atelier'
import ObjectList from '../../components/settings/ObjectList'
import { webhookCaName, webhookEventLabel } from './WebhookForm'
import WebhookDeliveriesModal from './WebhookDeliveriesModal'

export default function WebhooksSection({ webhooks, cas = null, webhooksLoading, webhookTesting, handleWebhookCreate, handleWebhookEdit, handleWebhookToggle, handleWebhookTest, setWebhookConfirmDelete, hasPermission }) {
  const { t } = useTranslation()
  const [deliveriesFor, setDeliveriesFor] = useState(null)
  // Test, enable and edit write a webhook (write:settings), deleting one is delete:settings
  const canWrite = hasPermission('write:settings')
  const canAdd = hasPermission('admin:system')
  const labels = (row) => (row.events || []).map((ev) => webhookEventLabel(t, ev))
  const events = (row) => {
    const all = labels(row)
    return all.length ? `${all.slice(0, 3).join(', ')}${all.length > 3 ? ` +${all.length - 3}` : ''}` : '—'
  }
  const caName = (row) => (row.ca_filter ? webhookCaName(t, cas, row.ca_filter) : t('webhooks.caFilterAll'))
  const deliveries = (row) => ({ id: 'deliveries', icon: 'clock', label: t('webhooks.deliveries.open'), onClick: () => setDeliveriesFor(row) })
  const actions = (row) => ({
    main: canWrite ? { id: 'test', icon: 'send', label: t('webhooks.test'), disabled: webhookTesting === row.id, onClick: () => handleWebhookTest(row) } : deliveries(row),
    more: [
      canWrite && deliveries(row),
      canWrite && { id: 'edit', icon: 'edit', label: t('common.edit'), onClick: () => handleWebhookEdit(row) },
      canWrite && { id: 'toggle', icon: row.enabled ? 'pause' : 'play', label: t(row.enabled ? 'common.disable' : 'common.enable'), write: true, onClick: () => handleWebhookToggle(row) },
      hasPermission('delete:settings') && { id: 'delete', icon: 'trash', label: t('common.delete'), write: true, danger: true, onClick: () => setWebhookConfirmDelete(row) },
    ],
  })
  return (
    <>
      <ObjectList scope="webhooks" icon="bell" label={t('webhooks.title')} rows={webhooks} loading={webhooksLoading}
        words={(row) => [row.name, row.url, caName(row), ...(row.events || []), ...labels(row)]} searchLabel={t('webhooks.searchPlaceholder')}
        columns={[
          { id: 'url', label: t('webhooks.url'), cell: (row) => <span className="mono">{row.url}</span>, title: (row) => row.url, kind: 'text', priority: 2, grow: true, sort: 'url', by: (row) => row.url },
          { id: 'events', label: t('webhooks.events'), cell: events, title: (row) => labels(row).join(', ') || undefined, kind: 'text', priority: 3, sort: 'events', by: (row) => (row.events || []).length },
          { id: 'ca', label: t('common.ca'), cell: caName, title: caName, kind: 'text', priority: 4, sort: 'ca', by: caName },
        ]}
        status={(row) => <Pill tone={row.enabled ? 'good' : 'muted'} label={t(row.enabled ? 'common.enabled' : 'common.disabled')} />} stateRank={(row) => (row.enabled ? 0 : 1)}
        actions={actions} onOpen={canWrite ? handleWebhookEdit : undefined}
        add={canAdd && <Btn tone="primary" icon="plus" onClick={handleWebhookCreate}>{t('webhooks.addWebhook')}</Btn>}
        empty={<EmptyBlock id="webhooks" icon="bell" title={t('webhooks.noWebhooks')} text={t('webhooks.noWebhooksDescription')}
          action={canAdd ? { label: t('webhooks.addWebhook'), icon: 'plus', onClick: handleWebhookCreate, primary: true } : undefined} />} />
      <WebhookDeliveriesModal webhook={deliveriesFor} onClose={() => setDeliveriesFor(null)}
        canRetry={hasPermission('write:settings') || hasPermission('admin:system')} />
    </>
  )
}
