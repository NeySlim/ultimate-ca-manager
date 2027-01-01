/** The filters the toolbar of the journal has no room for, and its export as filtered. */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AtelierDialog, Btn } from '../../components/atelier'
import { fetchPages } from '../../lib/fetchAllPages'
import { exportToCSV, exportToJSON } from '../../lib/utils'
import { Notice } from '../protocols/atelierParts'

const PAGE = 100
const MAX_ROWS = 10000

/** Each field is applied when it is left (Enter, Tab, a date picked): the journal matches a whole value. */
export function FiltersDialog({ chosen, onChange, onClear, narrowed, onClose }) {
  const { t } = useTranslation()
  const [key, setKey] = useState(chosen.key || '')
  const [certificate, setCertificate] = useState(chosen.certificate || '')
  const done = () => { onChange({ key: key.trim(), certificate: certificate.trim() }); onClose() }
  return (
    <AtelierDialog title={t('codeSigning.filtersTitle')} onClose={done} returnTo="code-signing-filters" testId="code-signing-filters-dialog">
      <form noValidate onSubmit={(e) => { e.preventDefault(); done() }}>
        <div className="form-fields">
          <label className="field">{t('codeSigning.filters.since')}
            <input type="date" name="since" value={chosen.since || ''} max={chosen.until || undefined} onChange={(e) => onChange({ since: e.target.value })} />
          </label>
          <label className="field">{t('codeSigning.filters.until')}
            <input type="date" name="until" value={chosen.until || ''} min={chosen.since || undefined} onChange={(e) => onChange({ until: e.target.value })} />
          </label>
          <label className="field full">{t('codeSigning.filters.key')}
            <input type="text" name="key" value={key} placeholder={t('codeSigning.keyFilterHint')} autoComplete="off" spellCheck={false} onChange={(e) => setKey(e.target.value)} />
          </label>
          <label className="field full">{t('codeSigning.filters.certificate')}
            <input type="text" name="certificate" className="mono" value={certificate} placeholder={t('codeSigning.certificateFilterHint')} autoComplete="off" spellCheck={false} onChange={(e) => setCertificate(e.target.value)} />
          </label>
        </div>
        <div className="modal-actions">
          {narrowed && <button type="button" className="btn quiet" data-action="reset-filters" onClick={() => { setKey(''); setCertificate(''); onClear() }}>{t('audit.resetFilters')}</button>}
          <button type="submit" className="btn primary" data-write="false">{t('audit.done')}</button>
        </div>
      </form>
    </AtelierDialog>
  )
}

export function SignaturesExport({ total, loader, onClose }) {
  const { t, i18n } = useTranslation()
  const [format, setFormat] = useState('csv')
  const [notice, setNotice] = useState(null)
  const [busy, setBusy] = useState(false)
  const columns = [
    ['requested_at', 'date'], ['file_name', 'declaredName'], ['file_type', 'fileTypesLabel'], ['digest_algorithm', 'digests'], ['digest', 'digest'],
    ['profile_name', 'profile'], ['key_name', 'key'], ['key_reference', 'keyReference'], ['key_prefix', 'keyPrefix'], ['username', 'keyOwner'], ['client_ip', 'sentFrom'],
    ['certificate_serial', 'certificateSerial'], ['certificate_sha256', 'certificateSha256'], ['timestamp_time', 'timestamp'], ['state', 'stateCode'],
  ].map(([key, label]) => ({ key, header: t(`codeSigning.${label}`) }))

  const run = async () => {
    setBusy(true)
    setNotice(null)
    try {
      const { rows, complete } = await fetchPages(loader, { perPage: PAGE, max: MAX_ROWS })
      if (!complete) { setNotice(t('table.exportFailed')); return }
      if (format === 'json') exportToJSON(rows, 'code-signatures')
      else exportToCSV(rows, columns, 'code-signatures')
      onClose()
    } catch {
      setNotice(t('table.exportFailed'))
    } finally {
      setBusy(false)
    }
  }
  return (
    <AtelierDialog size="narrow" title={t('table.exportData')} onClose={onClose} returnTo="code-signing-export">
      <p className="event-detail">{total > MAX_ROWS ? t('codeSigning.exportNewest', { max: new Intl.NumberFormat(i18n?.language || undefined).format(MAX_ROWS) }) : t('codeSigning.exportScope', { count: total })}</p>
      <div className="format-grid">
        {['csv', 'json'].map((f) => (
          <label key={f} className="format-option">
            <input type="radio" name="code-signatures-format" value={f} checked={format === f} onChange={() => setFormat(f)} />
            <span>{f.toUpperCase()}</span>
          </label>
        ))}
      </div>
      {notice && <Notice tone="warn" role="alert">{notice}</Notice>}
      <div className="modal-actions">
        <Btn onClick={onClose}>{t('common.cancel')}</Btn>
        <Btn tone="primary" icon="download" write={false} disabled={busy || undefined} onClick={run}>{t(format === 'json' ? 'table.exportJSON' : 'table.exportCSV')}</Btn>
      </div>
    </AtelierDialog>
  )
}
