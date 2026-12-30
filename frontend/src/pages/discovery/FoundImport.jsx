/**
 * The certificates ticked among those found, saved or imported together (#531): what the scan kept of
 * each is read, then the panel of the SSL Checker's host list takes them; nothing is connected to again.
 */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Modal, Notice } from '../../components/atelier'
import { discoveryService } from '../../services'
import { SslBatchSave } from '../tools/SslBatchSave'

const AT_ONCE = 4

// The panel's item of a certificate found, without data when it holds none that can be read
const savedItem = (cert, detail) => ({
  hostname: cert.sni_hostname || cert.target, port: cert.port || 443, data: detail?.inspection || undefined,
})

export function FoundImport({ certs, onClose, onDone, returnTo }) {
  const { t } = useTranslation()
  // Those ticked when it opened: the list read again behind it changes nothing here
  const [asked] = useState(certs)
  const [items, setItems] = useState(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    let live = true
    const out = []
    const queue = asked.map((cert, i) => [cert, i])
    const next = async () => {
      for (let job = queue.shift(); live && job; job = queue.shift()) {
        const [cert, i] = job
        const res = cert.status === 'error' ? null : await discoveryService.getById(cert.id).catch(() => null)
        out[i] = savedItem(cert, res?.data)
      }
    }
    Promise.all(Array.from({ length: AT_ONCE }, next)).then(() => { if (live) setItems(out) })
    return () => { live = false }
  }, [asked])
  const without = items?.filter((item) => !item.data).length ?? 0
  return (
    <Modal open size="lg" title={t('discovery.found.importTitle')} onClose={() => { if (!busy) onClose() }} returnTo={returnTo} testId="found-import">
      {!items && <p role="status">{t('common.loading')}</p>}
      {without > 0 && <Notice tone="warn">{t('discovery.found.withoutCertificate', { count: without })}</Notice>}
      {items && <SslBatchSave items={items} onBusy={(on) => { setBusy(on); if (!on) onDone() }} />}
    </Modal>
  )
}
