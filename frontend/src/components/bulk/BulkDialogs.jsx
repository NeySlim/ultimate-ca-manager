/**
 * The confirmation of a bulk action, naming the selected items, and its report, naming each item
 * the server refused with the reason it gave. useBulkAction renders both.
 */
import { useTranslation } from 'react-i18next'
import { AtelierDialog, Btn, Icon, RecordList, RecordRow } from '../atelier'

// The items a confirmation names; the rest are counted
const NAMED = 8

/** items: [{ id, name }]; danger: the confirm button's tone. */
export function BulkConfirmDialog({ title, message, items, confirmLabel, danger = true, loading = false, onConfirm, onClose }) {
  const { t } = useTranslation()
  const rest = items.length - NAMED
  return (
    <AtelierDialog title={title} size="narrow" onClose={onClose} testId="bulk-confirm">
      <p>{message}</p>
      <ul className="link-list" style={{ marginTop: 14 }} aria-label={t('bulk.selectedItems')} data-testid="bulk-confirm-items">
        {items.slice(0, NAMED).map((item) => <li key={item.id}>{item.name}</li>)}
        {rest > 0 && <li className="muted">{t('bulk.andMore', { count: rest })}</li>}
      </ul>
      <div className="modal-actions">
        <button type="button" className="btn" data-action="close-modal" disabled={loading || undefined} onClick={onClose}>{t('common.cancel')}</button>
        <Btn tone={danger ? 'danger' : 'primary'} disabled={loading || undefined} onClick={onConfirm}>{confirmLabel}</Btn>
      </div>
    </AtelierDialog>
  )
}

/** report: { action (its label), done, refused: [{ id, name, reason }] }. */
export function BulkReportDialog({ report, onClose }) {
  const { t } = useTranslation()
  return (
    <AtelierDialog title={t('bulk.reportTitle')} size="narrow" onClose={onClose} testId="bulk-report">
      <div className="notice warn"><Icon name="warning" />
        <span>{t('bulk.reportSummary', { action: report.action, done: report.done, refused: report.refused.length })}</span>
      </div>
      <p className="small muted" style={{ marginTop: 14 }}>{t('bulk.reportLead')}</p>
      <RecordList label={t('bulk.refusedItems')} step={10}>
        {report.refused.map((item) => (
          <RecordRow key={item.id} data-refused={item.id} title={item.name} meta={item.reason || t('bulk.noReason')}
            badge={<span className="rl-meta mono">#{item.id}</span>} />
        ))}
      </RecordList>
      <div className="modal-actions">
        <button type="button" className="btn primary" data-write="false" data-action="close-modal" onClick={onClose}>{t('common.close')}</button>
      </div>
    </AtelierDialog>
  )
}
