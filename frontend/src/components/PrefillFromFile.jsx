/**
 * « Prefill from a file » (#474) of the issue form and of Create CA: a chosen or pasted certificate
 * (PEM or DER) is read by the server in the detail shape, then handed to the form as a duplicate's
 * source. Only its first CERTIFICATE block is sent; nothing is stored. A CA certificate given to the
 * issue form, or a leaf to Create CA, is refused here with the form to use instead.
 */
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Icon } from './atelier/Icon'
import { casService, certificatesService } from '../services'
import { MAX_FILE_BYTES, readCertificateInput, refusedFileName } from '../lib/certificateFile'
import { isCaCertificate } from '../lib/duplicateCertificate'

const P = 'certificates.prefillFile.'
const ACCEPT = '.pem,.crt,.cer,.der,application/x-pem-file,application/x-x509-ca-cert,application/pkix-cert'

/**
 * @param {object} p
 * @param {'certificate'|'ca'} p.kind  the form it prefills
 * @param {(detail: object, file: { name: string, count: number }) => void} p.onRead
 */
export function PrefillFromFile({ kind, onRead }) {
  const { t } = useTranslation()
  const uid = useId().replace(/:/g, '')
  const [open, setOpen] = useState(false)
  const [paste, setPaste] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const read = async ({ bytes = null, text = null, name }) => {
    setError('')
    const input = readCertificateInput({ bytes, text })
    if (input.error) { setError(t(`${P}${input.error}`)); return }
    setBusy(true)
    try {
      const res = await (kind === 'ca' ? casService.prefill(input.pem) : certificatesService.prefill(input.pem))
      const detail = res?.data ?? res
      // isCaCertificate, the criterion of Duplicate: each certificate prefills its own form
      if (kind === 'ca' && !isCaCertificate(detail)) setError(t(`${P}notCa`))
      else if (kind !== 'ca' && isCaCertificate(detail)) setError(t(`${P}isCa`))
      else onRead(detail, { name: name || t(`${P}pasted`), count: input.count })
    } catch (err) {
      setError(err?.message || t('common.operationFailed'))
    } finally {
      setBusy(false)
    }
  }

  const choose = async (e) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    if (refusedFileName(file.name)) { setError(t(`${P}refusedType`)); return }
    if (file.size > MAX_FILE_BYTES) { setError(t(`${P}tooLarge`)); return }
    await read({ bytes: new Uint8Array(await file.arrayBuffer()), name: file.name })
  }

  return (
    <div className="prefill-file" data-testid="prefill-file">
      <button type="button" className="btn quiet" aria-expanded={open} aria-controls={`${uid}-panel`}
        onClick={() => setOpen((v) => !v)}>
        <Icon name="upload" />{t(`${P}action`)}
      </button>
      {open && (
        <div id={`${uid}-panel`} className="prefill-file-panel">
          <small id={`${uid}-hint`}>{t(`${P}hint`)}</small>
          <label className="btn">
            <input type="file" accept={ACCEPT} className="sr-only" disabled={busy} onChange={choose}
              aria-describedby={`${uid}-hint`} />
            {t(`${P}choose`)}
          </label>
          <label htmlFor={`${uid}-paste`}>{t(`${P}paste`)}</label>
          <textarea id={`${uid}-paste`} className="mono" rows={4} spellCheck="false" value={paste}
            placeholder="-----BEGIN CERTIFICATE-----" onChange={(e) => setPaste(e.target.value)} />
          <div className="actions">
            <button type="button" className="btn" disabled={busy || !paste.trim()}
              onClick={() => read({ text: paste })}>{t(`${P}read`)}</button>
          </div>
          {error && <p className="field-error" role="alert"><Icon name="warning" /><span>{error}</span></p>}
        </div>
      )}
    </div>
  )
}
