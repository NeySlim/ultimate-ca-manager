/**
 * The certificate of an order of the ACME client: its PEM without the chain, to copy, and its downloads. Its
 * key is copied without being shown: asked for at the click, it goes from the answer to the clipboard.
 */
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, PemFrame, Section } from '../../components/atelier'
import { useNotification } from '../../contexts'
import { useClipboard } from '../../hooks/useClipboard'
import { leafPem } from '../../lib/pem'
import { certificatesService } from '../../services'

export default function OrderCertificate({ order, certificate, canExportKey, onDownloadCert }) {
  const { t } = useTranslation()
  const { copy, copyLater, isCopied } = useClipboard()
  const { showError } = useNotification()
  const copying = useRef(false)
  const pem = leafPem(certificate?.pem)
  const copyKey = async () => {
    if (copying.current) return
    copying.current = true
    try {
      const done = await copyLater(() => certificatesService.exportKeyPem(order.certificate_id), 'key')
      if (!done) showError(t(window.isSecureContext ? 'acme.copyKeyRefused' : 'acme.copyKeyNeedsHttps'))
    } catch (error) {
      showError(error.message || t('acme.copyKeyRefused'))
    } finally {
      copying.current = false
    }
  }
  const copyButton = (key, icon, label, onClick) => (
    <Btn icon={isCopied(key) ? 'check' : icon} onClick={onClick}>{t(isCopied(key) ? 'common.copied' : label)}</Btn>
  )
  return (
    <Section title={t('common.certificate')} className="order-certificate">
      {pem && <PemFrame testId="order-certificate">{pem}</PemFrame>}
      <div className="row-actions">
        {pem && (
          <div className="row-actions">
            {copyButton('pem', 'copy', 'details.copyPem', () => copy(pem, 'pem'))}
            {canExportKey && certificate.has_private_key && copyButton('key', 'key', 'acme.copyKey', copyKey)}
          </div>
        )}
        <div className="row-actions">
          <Btn icon="download" onClick={() => onDownloadCert(order, 'pem', false)}>{t('acme.downloadCert')}</Btn>
          <Btn icon="key" disabled={!canExportKey || undefined} title={canExportKey ? undefined : t('export.noKeyPermission')}
            onClick={() => onDownloadCert(order, 'pem', true)}>{t('acme.downloadWithKey')}</Btn>
        </div>
      </div>
    </Section>
  )
}
