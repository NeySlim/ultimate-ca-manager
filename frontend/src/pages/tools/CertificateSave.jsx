/**
 * Download and import of a certificate the tools read (#480): the SSL Checker's server certificate,
 * one per host of a list, or the Certificate Decoder's subject. Each instance keeps its own format,
 * chain choice and import outcome; no other connection is made to read the certificate again.
 */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { certificatesService, truststoreService } from '../../services'
import { useNotification } from '../../contexts'
import { usePermission } from '../../hooks/usePermission'
import { downloadBlob } from '../../lib/utils'
import { sanitizeDownloadName } from '../../lib/filename'
import { Btn, Pill, RecordList, RecordRow } from '../../components/atelier'
import { SettingsGroup } from '../../components/atelier/SettingsView'
import { Notice, SegmentedField, ToggleSwitch } from '../../components/atelier/Form'
import { certName, issuancePath } from './chain'

const pemToDer = (pem) => Uint8Array.from(atob(pem.replace(/-----[A-Z ]+-----|\s/g, '')), (c) => c.charCodeAt(0))
// A refusal in the page language: its code when the answer carries a known one, else a label
// for its status followed by the server's own text. Only the already_stored code reads as such:
// a 409 also answers several matching records or a CA changed during the import
const REFUSAL_CODES = { cross_certificate_detected: 'tools.importRefusedCrossCertificate' }
const LABELLED_CODES = { already_stored: 'tools.importRefusedConflict' }
const REFUSAL_STATUSES = { 403: 'tools.importRefusedForbidden' }
const refusalText = (t, error) => {
  const code = error?.data?.details?.code
  const coded = REFUSAL_CODES[code]
  if (coded) return t(coded)
  const detail = error?.data?.detail || error?.message
  const label = t(LABELLED_CODES[code] || REFUSAL_STATUSES[error?.status] || 'tools.importRefused')
  return detail ? `${label}: ${detail}` : label
}
const TARGET_WORDS = { certificates: 'common.certificates', cas: 'common.cas', truststore: 'common.trustStore' }
// The words that name the certificate saved: the server's, or the one the decoder read
const VARIANT_KEYS = {
  server: { chainHint: 'tools.includeChainHint', truststore: 'tools.chainNeedsTruststore', der: 'tools.derLeafOnly' },
  decoded: { chainHint: 'tools.includeChainHintDecoded', truststore: 'tools.chainNeedsTruststoreDecoded', der: 'tools.derSubjectOnly' },
}

/**
 * leaf: the certificate saved (pem, subject, is_ca, completes_pending_request: a CA taking a waiting request's key); chain: the others, its issuance path first
 * (on_path); offerChain: whether "include the chain" is offered; fromPkcs12: the input held a key.
 */
export function CertificateSave({ id, leaf, chain = [], fileBase, offerChain = true, variant = 'server', fromPkcs12 = false }) {
  const { t } = useTranslation()
  const { showSuccess, showError } = useNotification()
  const { hasPermission } = usePermission()
  const [format, setFormat] = useState('pem')
  const [withChain, setWithChain] = useState(false)
  const [imported, setImported] = useState(null)
  const keys = VARIANT_KEYS[variant]
  const includeChain = offerChain && withChain
  const path = issuancePath(chain)

  // The certificate import stores a CA certificate among the CAs, which asks write:cas too
  const asCa = Boolean(leaf.is_ca)
  const mayImport = hasPermission('write:certificates') && (!asCa || hasPermission('write:cas'))
  const filename = sanitizeDownloadName(fileBase || certName(leaf) || 'certificate',
    format === 'der' ? '.der' : includeChain ? '-fullchain.pem' : '.pem')

  // A bundle (RFC 8446 §4.4.2): the certificate, then the CAs of its issuance path; the
  // self-signed root is left out, the peer already holds its trust anchors
  const download = () => {
    const blob = format === 'der'
      ? new Blob([pemToDer(leaf.pem)], { type: 'application/pkix-cert' })
      : new Blob([[leaf, ...(includeChain ? path.filter((c) => !c.self_signed) : [])].map((c) => c.pem).join('')],
        { type: 'application/x-pem-file' })
    downloadBlob(blob, filename)
    showSuccess(t('tools.downloaded', { filename }))
  }

  // The usual import routes: the certificate alone, never its key nor a replacement of a stored
  // one; the CAs of its issuance path go to the trust store, the root included
  const runImport = async () => {
    setImported({ busy: true, items: [] })
    const items = []
    const attempt = async (name, target, call) => {
      try {
        await call()
        items.push({ name, target, ok: true })
      } catch (error) {
        items.push({ name, target, ok: false, message: refusalText(t, error) })
      }
    }
    const form = new FormData()
    form.append('pem_content', leaf.pem)
    form.append('name', certName(leaf))
    form.append('import_key', 'false')
    form.append('update_existing', 'false')
    await attempt(certName(leaf), asCa ? 'cas' : 'certificates', () => certificatesService.import(form))
    if (includeChain && hasPermission('write:truststore')) {
      for (const c of path) {
        await attempt(certName(c), 'truststore', () => truststoreService.add({
          name: certName(c), certificate_pem: c.pem, purpose: c.self_signed ? 'root_ca' : 'intermediate_ca',
        }))
      }
    }
    setImported({ busy: false, items })
    if (items.every((item) => item.ok)) showSuccess(t('tools.importDone'))
    else showError(t('tools.importPartlyFailed'))
  }

  const pill = (ok, words) => <Pill tone={ok ? 'good' : 'bad'} label={words} />
  return (
    <SettingsGroup legend={t('tools.saveCertificate')} grid={false} wide>
      <SegmentedField id={`${id}-format`} label={t('tools.outputFormat')} pressed={(v) => format === v} onPick={setFormat}
        options={[{ value: 'pem', label: 'PEM' }, { value: 'der', label: 'DER' }]}
        hint={format === 'der' ? t(keys.der) : undefined} />
      {offerChain && (
        <ToggleSwitch id={`${id}-chain`} label={t('tools.includeChain')} description={t(keys.chainHint)}
          checked={withChain} onChange={setWithChain} />
      )}
      {hasPermission('write:certificates') && (
        <Notice tone={mayImport ? undefined : 'warn'}>
          {[t(!asCa ? 'tools.importAsCertificate' : leaf.completes_pending_request ? 'tools.importAsCaWithRequestKey' : 'tools.importAsCa'),
            !mayImport && t('tools.caImportNeedsWriteCas'),
            fromPkcs12 && t('tools.pkcs12KeyNotImported')].filter(Boolean).join(' ')}
        </Notice>
      )}
      {mayImport && includeChain && !hasPermission('write:truststore') && <Notice tone="warn">{t(keys.truststore)}</Notice>}
      <div className="settings-actions">
        <Btn write={false} icon="download" onClick={download}>{t('tools.download', { filename })}</Btn>
        {mayImport && (
          <Btn tone="primary" icon="upload" disabled={imported?.busy || undefined} onClick={runImport}>{t('tools.importIntoUcm')}</Btn>
        )}
      </div>
      {imported?.items.length > 0 && (
        <RecordList label={t('tools.importResults')}>
          {imported.items.map((item, i) => (
            <RecordRow key={i} title={item.name}
              meta={[t(TARGET_WORDS[item.target]), item.message].filter(Boolean).join(' · ')}
              badge={pill(item.ok, item.ok ? t('common.imported') : t('tools.notImported'))} />
          ))}
        </RecordList>
      )}
    </SettingsGroup>
  )
}
