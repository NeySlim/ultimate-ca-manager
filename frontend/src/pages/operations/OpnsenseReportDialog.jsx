/**
 * The report of an OPNsense import that returned messages (#504): its counts, then every message
 * (rows refused, CAs or certificates already held, notes on completed CAs), none cut.
 */
import { useTranslation } from 'react-i18next'
import { AtelierDialog, Icon, RecordList, RecordRow } from '../../components/atelier'

/** report: { imported, completed, skipped, messages: [string] } */
export function OpnsenseReportDialog({ report, onClose }) {
  const { t } = useTranslation()
  return (
    <AtelierDialog title={t('importExport.opnsense.reportTitle')} size="narrow" onClose={onClose} testId="opnsense-report">
      <div className="notice warn"><Icon name="warning" />
        <span>{t('importExport.opnsense.reportSummary', {
          imported: report.imported, completed: report.completed, skipped: report.skipped, messages: report.messages.length,
        })}</span>
      </div>
      <div style={{ marginTop: 14 }}>
        <RecordList label={t('importExport.opnsense.importMessages', { count: report.messages.length })} step={10}>
          {report.messages.map((message, i) => <RecordRow key={i} title={message} />)}
        </RecordList>
      </div>
      <div className="modal-actions">
        <button type="button" className="btn primary" data-write="false" data-action="close-modal" onClick={onClose}>{t('common.close')}</button>
      </div>
    </AtelierDialog>
  )
}
