/**
 * The page of a single service (EST, time-stamping): its state line, its sheet, and its settings behind the
 * second tab. Nothing configured: what the service needs and the way to it, no sheet.
 */
import { Suspense } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadCause, LoadError, PageHead, SkeletonPanel, Zone } from '../../components/atelier'
import { SetupEmptyBlock } from '../../components/shell/SetupEmptyBlock'
import { usePermission } from '../../hooks'
import { ProtocolStatus, ProtocolStatusWaiting } from './ProtocolStatus'
import { ViewSwitch } from './atelierParts'

/**
 * @param {'est'|'tsa'} id  names the texts (`<id>.emptyTitle`…), the tabs and the blocks of the page
 * @param {{loading, error, config, stats, reload}} service  useService
 * @param {string} view  'sheet' or 'config'
 * @param {object|null} status  what the state line shows beside the figures; null: nothing is configured
 */
export function ServicePage({ id, icon, title, service, view, onView, write, status, sheet, settings }) {
  const { t } = useTranslation()
  const { hasPermission } = usePermission()
  const { loading, error, stats, reload, cas, listsError, reloadLists } = service
  const wait = <SkeletonPanel label={t('common.loading')} />
  return (
    <Zone>
      <PageHead title={title} />
      {loading && <ProtocolStatusWaiting />}
      {!loading && !error && status && <ProtocolStatus label={title} lastOperation={stats.last_operation_at} lastFailure={stats.last_failure_at} {...status} />}
      <ViewSwitch id={`${id}-view`} label={t('protocols.view')} value={view} onChange={onView}
        options={[{ value: 'sheet', label: t('protocols.service') }, { value: 'config', label: t('common.settings') }]}>
        {loading ? wait : error ? (
          <LoadError id={id} journal={hasPermission('read:audit') ? '/audit' : undefined} title={t(`messages.errors.loadFailed.${id}`)} onRetry={reload}
            cause={<LoadCause error={{ status: error.status, request: error.status && `GET /api/v2/${id}/config`, message: error.message }} />} />
        ) : view === 'config' && listsError && !cas ? (
          <LoadError id={`${id}-lists`} title={t(`messages.errors.loadFailed.${id}`)} cause={<LoadCause error={listsError} />} onRetry={reloadLists} />
        ) : view === 'config' ? <Suspense fallback={wait}>{settings}</Suspense> : status ? <div className="module-detail service-sheet">{sheet}</div> : (
          <SetupEmptyBlock id={id} icon={icon} title={t(`${id}.emptyTitle`)} text={t(`${id}.emptyText`)}
            action={hasPermission(write) ? { label: t('common.configure'), icon: 'settings', primary: true, onClick: () => onView('config') } : undefined} />
        )}
      </ViewSwitch>
    </Zone>
  )
}
