/**
 * The certificate request (CSR) of an ACME order, shared by the client, proxy and local docks: a copy,
 * its download in PEM or DER, and its PEM. Without one: when it is made, if that is still to come (`madeLater`).
 */
import { useTranslation } from 'react-i18next'
import { Btn, PemFrame, Section } from '../../components/atelier'
import { useClipboard } from '../../hooks/useClipboard'
import { downloadBlob } from '../../lib/utils'
import { sanitizeDownloadName } from '../../lib/filename'
import { pemToDer } from '../../lib/pem'

export default function OrderCsr({ csr, name, madeLater = false }) {
  const { t } = useTranslation()
  const { copy, isCopied } = useClipboard()
  if (!csr?.pem) return madeLater ? <Section title={t('acme.orderCsr')}><p className="muted small">{t('acme.csrMadeLater')}</p></Section> : null
  const copied = isCopied('csr')
  const save = (body, type, extension) => downloadBlob(new Blob([body], { type }), sanitizeDownloadName(name.replace(/^\*\./, 'wildcard.'), extension))
  return (
    <Section title={t('acme.orderCsr')}>
      <div className="row-actions">
        <Btn icon={copied ? 'check' : 'copy'} onClick={() => copy(csr.pem, 'csr')}>{t(copied ? 'common.copied' : 'details.copyPem')}</Btn>
        <Btn icon="download" onClick={() => save(csr.pem, 'application/x-pem-file', '.csr')}>{t('acme.downloadCsrPem')}</Btn>
        <Btn icon="download" onClick={() => save(pemToDer(csr.pem), 'application/pkcs10', '.der')}>{t('acme.downloadCsrDer')}</Btn>
      </div>
      <PemFrame testId="order-csr" label={t('acme.orderCsr')}>{csr.pem}</PemFrame>
    </Section>
  )
}
