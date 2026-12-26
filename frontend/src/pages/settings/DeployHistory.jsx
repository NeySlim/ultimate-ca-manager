/** The last deliveries of every target: what went where, when, and the failed ones to send again. */
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { EmptyBlock, LoadCause, LoadError, Pill } from '../../components/atelier'
import ObjectList from '../../components/settings/ObjectList'
import { deployService } from '../../services'
import { useNotification } from '../../contexts'
import { useInFlight } from '../../hooks/useInFlight'
import { formatDate } from '../../lib/utils'

const SHOWN = 200
const TONE = { delivered: 'good', pending: 'warn', failed: 'bad' }
// What asks for an action first
const RANK = { failed: 0, pending: 1, delivered: 2 }
const NEWEST = { key: 'date', asc: false }

export default function DeployHistory({ hasPermission }) {
  const { t } = useTranslation()
  const { showSuccess, showError } = useNotification()
  const [rows, setRows] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [busy, run] = useInFlight()

  const load = useCallback(async () => {
    try {
      setRows((await deployService.getDeliveries({ limit: SHOWN })).data || [])
      setError(null)
    } catch (e) { setError(e) } finally { setLoading(false) }
  }, [])
  useEffect(() => { load() }, [load])

  const retry = (row) => run(async () => {
    try {
      await deployService.retryDelivery(row.id)
      showSuccess(t('webhooks.deliveries.requeued'))
      await load()
    } catch (e) { showError(e.message || t('webhooks.deliveries.retryFailed')) }
  })
  if (error && !rows.length) return <LoadError id="deploy-history" title={t('deploy.loadFailed')} cause={<LoadCause error={error} />} onRetry={load} />

  const object = (row) => row.object_name || t('deploy.history.removed')
  const when = (row) => row.delivered_at || row.created_at
  const canRetry = hasPermission('write:deploy')
  return (
    <ObjectList scope="history" icon="cert" label={t('deploy.history.title')} rows={rows} loading={loading} sort={NEWEST} nameOf={object}
      rowLabel={(row) => `${object(row)}, ${row.target_name || '—'}`} words={(row) => [row.object_name, row.target_name, row.last_error]} searchLabel={t('deploy.history.search')}
      columns={[
        { id: 'target', label: t('deploy.history.target'), cell: (row) => row.target_name || '—', kind: 'text', priority: 2, sort: 'target', by: (row) => row.target_name },
        { id: 'date', label: t('common.date'), cell: (row) => formatDate(when(row), { time: true }), kind: 'fit', priority: 2, sort: 'date', by: (row) => Date.parse(when(row)) },
        { id: 'cause', label: t('common.details'), cell: (row) => (row.status === 'delivered' ? '—' : row.last_error || '—'), title: (row) => row.last_error || undefined, kind: 'text', priority: 3, grow: true },
      ]}
      status={(row) => <Pill tone={TONE[row.status] || 'muted'} label={t(`deploy.status.${row.status}`, { defaultValue: row.status })} />} stateRank={(row) => RANK[row.status] ?? 3}
      actions={canRetry && rows.some((row) => row.status === 'failed') ? (row) => (row.status === 'failed'
        ? { main: { id: 'retry', icon: 'refresh', label: t('webhooks.deliveries.retry'), write: true, disabled: busy, onClick: () => retry(row) } } : null) : undefined}
      empty={<EmptyBlock id="deploy-history" icon="clock" title={t('webhooks.deliveries.empty')} text={t('deploy.history.emptyText')} />} />
  )
}
