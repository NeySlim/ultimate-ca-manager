/**
 * The certificate request (CSR) of an ACME order, shared by the client, proxy and local docks: its PEM,
 * a copy, and its download in PEM or DER. An order without one shows nothing.
 */
import { useTranslation } from 'react-i18next'
import { Btn, Section } from '../../components/atelier'
import { useClipboard } from '../../hooks/useClipboard'
import { downloadBlob } from '../../lib/utils'
import { sanitizeDownloadName } from '../../lib/filename'
import { pemToDer } from '../../lib/pem'

export default function OrderCsr({ csr, name }) {
  const { t } = useTranslation()
  const { copy, isCopied } = useClipboard()
  if (!csr?.pem) return null
  const copied = isCopied('csr')
  const save = (body, type, extension) => downloadBlob(new Blob([body], { type }), sanitizeDownloadName(name.replace(/^\*\./, 'wildcard.'), extension))
  return (
    <Section title={t('acme.orderCsr')}>
      <pre className="code-preview" data-testid="order-csr">{csr.pem}</pre>
      <div className="row-actions">
        <Btn icon={copied ? 'check' : 'copy'} onClick={() => copy(csr.pem, 'csr')}>{t(copied ? 'common.copied' : 'details.copyPem')}</Btn>
        <Btn icon="download" onClick={() => save(csr.pem, 'application/x-pem-file', '.csr')}>{t('acme.downloadCsrPem')}</Btn>
        <Btn icon="download" onClick={() => save(pemToDer(csr.pem), 'application/pkcs10', '.der')}>{t('acme.downloadCsrDer')}</Btn>
      </div>
    </Section>
  )
}
