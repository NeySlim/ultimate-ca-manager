/**
 * Download and import of a certificate the tools read (#480): the SSL Checker's server certificate,
 * one per host of a list, or the Certificate Decoder's subject. Each instance keeps its own format,
 * chain choice and import outcome; no other connection is made to read the certificate again.
 */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNotification } from '../../contexts'
import { usePermission } from '../../hooks/usePermission'
import { downloadBlob } from '../../lib/utils'
import { sanitizeDownloadName } from '../../lib/filename'
import { Btn, Pill, RecordList, RecordRow } from '../../components/atelier'
import { SettingsGroup } from '../../components/atelier/SettingsView'
import { Notice, SegmentedField, ToggleSwitch } from '../../components/atelier/Form'
import { certName, issuancePath, pemBundle } from './chain'
import { importLeaf, importTarget, mayImportLeaf, sendCertificate, trustCa } from './importCertificate'

const pemToDer = (pem) => Uint8Array.from(atob(pem.replace(/-----[A-Z ]+-----|\s/g, '')), (c) => c.charCodeAt(0))
const TARGET_WORDS = { certificates: 'common.certificates', cas: 'common.cas', truststore: 'common.trustStore' }
// The words that name the certificate saved: the server's, or the one the decoder read
const VARIANT_KEYS = {
  server: { chainHint: 'tools.includeChainHint', truststore: 'tools.chainNeedsTruststore', der: 'tools.derLeafOnly' },
  decoded: { chainHint: 'tools.includeChainHintDecoded', truststore: 'tools.chainNeedsTruststoreDecoded', der: 'tools.derSubjectOnly' },
}

/**
 * leaf: the certificate saved (pem, subject, is_ca, completes_pending_request: a CA taking a waiting request's key); chain: the others, its issuance path first
 * (on_path); offerChain: whether "include the chain" is offered; fromPkcs12: the input held a key;
 * onImported(): called once something was stored.
 */
export function CertificateSave({ id, leaf, chain = [], fileBase, offerChain = true, variant = 'server', fromPkcs12 = false, onImported }) {
  const { t } = useTranslation()
  const { showSuccess, showError } = useNotification()
  const { hasPermission } = usePermission()
  const [format, setFormat] = useState('pem')
  const [withChain, setWithChain] = useState(false)
  const [imported, setImported] = useState(null)
  const keys = VARIANT_KEYS[variant]
  const includeChain = offerChain && withChain
  const path = issuancePath(chain)

  const asCa = Boolean(leaf.is_ca)
  const mayImport = mayImportLeaf(leaf, hasPermission)
  const filename = sanitizeDownloadName(fileBase || certName(leaf) || 'certificate',
    format === 'der' ? '.der' : includeChain ? '-fullchain.pem' : '.pem')

  const download = () => {
    const blob = format === 'der'
      ? new Blob([pemToDer(leaf.pem)], { type: 'application/pkix-cert' })
      : new Blob([pemBundle(leaf, path, includeChain)], { type: 'application/x-pem-file' })
    downloadBlob(blob, filename)
    showSuccess(t('tools.downloaded', { filename }))
  }

  // The shared import: the certificate, then the CAs of its path when the chain is included
  const runImport = async () => {
    setImported({ busy: true, items: [] })
    const steps = [{ name: certName(leaf), target: importTarget(leaf), call: importLeaf(leaf) }]
    if (includeChain && hasPermission('write:truststore')) {
      for (const c of path) steps.push({ name: certName(c), target: 'truststore', call: trustCa(c) })
    }
    const items = []
    for (const { name, target, call } of steps) {
      const { ok, message } = await sendCertificate(call, t)
      items.push({ name, target, ok, message })
    }
    setImported({ busy: false, items })
    if (items.some((item) => item.ok)) onImported?.()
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
