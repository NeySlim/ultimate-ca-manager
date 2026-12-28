/**
 * The confirmation of a bulk action, naming the selected items, and its report, naming each item
 * the server refused with the reason it gave. useBulkAction renders both.
 */
import { useTranslation } from 'react-i18next'
import { AtelierDialog, Btn, Icon, RecordList, RecordRow } from '../atelier'

// The items a confirmation names; the rest are counted
const NAMED = 8

/** The selected items a confirmation names (items: [{ id, name }]): eight, then how many more. */
export function BulkItemList({ items, style }) {
  const { t } = useTranslation()
  const rest = items.length - NAMED
  return (
    <ul className="link-list" style={{ marginTop: 14, ...style }} aria-label={t('bulk.selectedItems')} data-testid="bulk-confirm-items">
      {items.slice(0, NAMED).map((item) => <li key={item.id}>{item.name}</li>)}
      {rest > 0 && <li className="muted">{t('bulk.andMore', { count: rest })}</li>}
    </ul>
  )
}

/** items: [{ id, name }]; danger: the confirm button's tone; note: what the server will refuse; refused: it is all of them; alternative: another way, { label, onClick }; children: a choice the action takes. */
export function BulkConfirmDialog({ title, message, items, confirmLabel, danger = true, loading = false, note, refused = false, alternative, children, onConfirm, onClose }) {
  const { t } = useTranslation()
  return (
    <AtelierDialog title={title} size="narrow" onClose={onClose} testId="bulk-confirm">
      <p>{message}</p>
      {note && <p className="notice warn" style={{ margin: '14px 0 0' }}><Icon name="warning" /><span>{note}</span></p>}
      <BulkItemList items={items} />
      {children}
      <div className="modal-actions">
        <button type="button" className="btn" data-action="close-modal" disabled={loading || undefined} onClick={onClose}>{t('common.cancel')}</button>
        {alternative && <Btn disabled={loading || undefined} onClick={alternative.onClick}>{alternative.label}</Btn>}
        <Btn tone={danger ? 'danger' : 'primary'} disabled={loading || refused || undefined} onClick={onConfirm}>{confirmLabel}</Btn>
      </div>
    </AtelierDialog>
  )
}

/**
 * report: { action (its label), done, refused: [{ id, name, reason }], open(id) when the items open in the dock }.
 * Two refusals of the same name are told apart by a link that opens each, else by their id.
 */
export function BulkReportDialog({ report, onClose }) {
  const { t } = useTranslation()
  const named = new Map()
  for (const item of report.refused) named.set(item.name, (named.get(item.name) || 0) + 1)
  const titleOf = (item) => {
    if (named.get(item.name) < 2) return item.name
    if (report.open) return <button type="button" className="text-link" onClick={() => report.open(item.id)}>{item.name}</button>
    return `${item.name} (#${item.id})`
  }
  return (
    <AtelierDialog title={t('bulk.reportTitle')} size="narrow" onClose={onClose} testId="bulk-report">
      <div className="notice warn"><Icon name="warning" />
        <span>{t('bulk.reportSummary', { action: report.action, done: report.done, refused: report.refused.length })}</span>
      </div>
      <p className="small muted" style={{ marginTop: 14 }}>{t('bulk.reportLead')}</p>
      <RecordList label={t('bulk.refusedItems')} step={10}>
        {report.refused.map((item) => (
          <RecordRow key={item.id} data-refused={item.id} title={titleOf(item)} meta={item.reason || t('bulk.noReason')} />
        ))}
      </RecordList>
      <div className="modal-actions">
        <button type="button" className="btn primary" data-write="false" data-action="close-modal" onClick={onClose}>{t('common.close')}</button>
      </div>
    </AtelierDialog>
  )
}
