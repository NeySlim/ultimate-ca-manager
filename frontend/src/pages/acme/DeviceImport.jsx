import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { acmeService } from '../../services'
import { useInFlight } from '../../hooks/useInFlight'
import { Field, Notice } from '../protocols/atelierParts'

/** Devices from a CSV file; what was not imported stays shown, by line, until the dialog closes. */
export default function DeviceImport({ onClose, onImported }) {
  const { t } = useTranslation()
  const [file, setFile] = useState(null)
  const [error, setError] = useState(null)
  const [result, setResult] = useState(null)
  const [busy, run] = useInFlight()

  const submit = (e) => {
    e.preventDefault()
    if (!file) { setError(t('acme.devices.importPick')); return }
    run(async () => {
      setError(null)
      try {
        const res = await acmeService.importDevices(file)
        setResult(res.data)
        onImported()
      } catch (err) {
        setError(err.message || t('acme.devices.importFailed'))
      }
    })
  }

  if (result) {
    return (
      <>
        <Notice role="status">{t('acme.devices.imported', { count: result.imported })}</Notice>
        {result.skipped > 0 && (
          <>
            <Notice tone="warn">{t('acme.devices.importSkipped', { count: result.skipped })}</Notice>
            <ul className="record-list" data-testid="acme-device-import-errors">
              {result.errors.map((row) => <li key={row.line}><div className="rl-main">{t('acme.devices.importLine', row)}</div></li>)}
            </ul>
          </>
        )}
        <div className="modal-actions">
          <button type="button" className="btn primary" data-write="false" onClick={onClose}>{t('common.close')}</button>
        </div>
      </>
    )
  }
  return (
    <form noValidate onSubmit={submit}>
      <div className="form-fields">
        <Field id="acme-device-file" label={t('acme.devices.importFile')} hint={t('acme.devices.importHint')} hintMode="line" error={error} full>
          {(p) => <input {...p} type="file" accept=".csv,text/csv" onChange={(e) => { setFile(e.target.files?.[0] || null); setError(null) }} />}
        </Field>
        <div className="field full"><pre className="code-preview">{'identifier,name,san_email,san_dns\nC02ABCDEF123,alice-iphone,alice@example.com,'}</pre></div>
      </div>
      <div className="modal-actions">
        <button type="button" className="btn" data-action="close-modal" onClick={onClose}>{t('common.cancel')}</button>
        <button type="submit" className="btn primary" disabled={busy || undefined} aria-busy={busy || undefined}>{t('acme.devices.import')}</button>
      </div>
    </form>
  )
}
