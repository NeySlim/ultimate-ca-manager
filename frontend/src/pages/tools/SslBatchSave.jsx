/**
 * The certificates of a checked host list saved at once (#480): a ZIP of one PEM per host, and an
 * import through the routes of a single one, announced in full before anything is sent, one
 * certificate after the other, stoppable, stopped when the page goes.
 */
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNotification } from '../../contexts'
import { usePermission } from '../../hooks/usePermission'
import { downloadBlob } from '../../lib/utils'
import { Btn, Pill, RecordList, RecordRow } from '../../components/atelier'
import { SettingsGroup } from '../../components/atelier/SettingsView'
import { Modal, Notice, ToggleSwitch } from '../../components/atelier/Form'
import { certName } from './chain'
import { importLeaf, sendCertificate, trustCa } from './importCertificate'
import { ZIP_NAME, buildZip, importPlan, savedHosts, zipFiles } from './sslBatchSave'

const TARGET_WORDS = { certificates: 'common.certificates', cas: 'common.cas', truststore: 'common.trustStore' }
// [tone, words] of each outcome; already stored is no failure: a list imported twice ends clean
const OUTCOMES = {
  imported: ['good', 'common.imported'], already: ['muted', 'tools.importRefusedConflict'], failed: ['bad', 'tools.notImported'],
  notSent: ['muted', 'tools.batchNotSent'], blocked: ['warn', 'tools.batchNotSent'], waiting: ['muted', 'tools.stateWaiting'],
}
const outcomeOf = (result) => (!result ? 'waiting' : result.ok ? 'imported' : result.already ? 'already' : result.stopped ? 'notSent' : 'failed')

/** items: the rows of the list (hostname, port, data); onBusy(true|false): an import starts or ends. */
export function SslBatchSave({ items, onBusy }) {
  const { t } = useTranslation()
  const { showSuccess, showError } = useNotification()
  const { hasPermission } = usePermission()
  const [withChain, setWithChain] = useState(false)
  const [asked, setAsked] = useState(null)
  const [run, setRun] = useState(null)
  const stop = useRef(false)
  // Leaving the page stops the import: nothing is sent once it is gone
  useEffect(() => () => { stop.current = true }, [])
  const hosts = savedHosts(items)
  if (!hosts.length) return null
  const busy = Boolean(run?.running)

  const download = async () => {
    const files = zipFiles(items, withChain)
    downloadBlob(new Blob([await buildZip(files)], { type: 'application/zip' }), ZIP_NAME)
    showSuccess(t('tools.downloaded', { filename: ZIP_NAME }))
  }

  // The rows as they stand now: a later check of the list changes nothing in this import
  const ask = () => setAsked(importPlan(items.map((item) => ({ ...item })), { includeChain: withChain, hasPermission }))

  const wait = async (seconds) => {
    const until = Date.now() + Math.max(seconds, 0) * 1000
    while (!stop.current && Date.now() < until) {
      await new Promise((resolve) => setTimeout(resolve, Math.min(250, until - Date.now())))
    }
    return !stop.current
  }

  const start = async () => {
    const plan = asked
    setAsked(null)
    stop.current = false
    const results = []
    const show = (running) => setRun({ plan, results: [...results], running, stopped: stop.current })
    onBusy?.(true)
    show(true)
    for (const { cert, kind } of plan.sends) {
      if (stop.current) results.push({ ok: false, stopped: true })
      else results.push(await sendCertificate(kind === 'ca' ? trustCa(cert) : importLeaf(cert), t, wait))
      show(true)
    }
    show(false)
    onBusy?.(false)
    // A stop asked, or the page left: the status line says it all, no message on top
    if (stop.current) return
    if (results.some((r) => !r.ok && !r.already)) showError(t('tools.importPartlyFailed'))
    else showSuccess(t('tools.importDone'))
  }

  const rowOutcome = (row, results) => (row.blocked ? 'blocked' : outcomeOf(results[row.send]))
  const rowMeta = (row, results) => [
    row.hosts ? row.hosts.join(', ') : null,
    t(TARGET_WORDS[row.target]),
    row.sameAs && t('tools.batchSameAs', { host: row.sameAs }),
    row.blocked ? t('tools.caImportNeedsWriteCas') : results[row.send]?.message,
  ].filter(Boolean).join(' · ')
  // Counted per certificate sent, a host serving one another host serves counted once
  const counts = run && run.plan.sends.reduce((sum, _send, i) => {
    sum[outcomeOf(run.results[i])] += 1
    return sum
  }, { imported: 0, already: 0, failed: 0, waiting: 0, notSent: run.plan.rows.filter((row) => row.blocked).length })

  return (
    <SettingsGroup legend={t('tools.batchSave')} grid={false} wide>
      <p className="muted small">{t('tools.batchSaveHosts', { count: hosts.length })}</p>
      <ToggleSwitch id="tool-ssl-batch-chain" label={t('tools.includeChain')} description={t('tools.batchIncludeChainHint')}
        checked={withChain} onChange={setWithChain} disabled={busy} />
      <div className="settings-actions">
        <Btn write={false} icon="download" onClick={download}>{t('tools.download', { filename: ZIP_NAME })}</Btn>
        {hasPermission('write:certificates') && (
          <Btn tone="primary" icon="upload" disabled={busy || undefined} onClick={ask}>{t('tools.importIntoUcm')}</Btn>
        )}
        {busy && (
          <Btn write={false} icon="close" disabled={run.stopped || undefined}
            onClick={() => { stop.current = true; setRun((was) => ({ ...was, stopped: true })) }}>{t('tools.batchStop')}</Btn>
        )}
      </div>
      {run && (
        <p role="status">
          {run.running
            ? t('tools.batchImporting', { done: run.results.length, total: run.plan.sends.length })
            : t('tools.batchImportSummary', counts)}
        </p>
      )}
      {run && (
        <RecordList label={t('tools.importResults')}>
          {run.plan.rows.map((row, i) => {
            const [tone, words] = OUTCOMES[rowOutcome(row, run.results)]
            return (
              <RecordRow key={i} title={row.host ? `${row.host} · ${row.name}` : row.name} meta={rowMeta(row, run.results)}
                badge={<Pill tone={tone} label={t(words)} />} />
            )
          })}
        </RecordList>
      )}
      {asked && <ImportConfirm plan={asked} includeChain={withChain} onCancel={() => setAsked(null)} onConfirm={start} />}
    </SettingsGroup>
  )
}

// Everything the import will do, before it does it: the count, the CAs among the Certificate
// Authorities, what is not sent, and every CA the trust store will take (matched by name alone)
function ImportConfirm({ plan, includeChain, onCancel, onConfirm }) {
  const { t } = useTranslation()
  const { hasPermission } = usePermission()
  const leaves = plan.sends.filter((s) => s.kind === 'leaf').length
  const same = plan.rows.filter((row) => row.sameAs).length
  const asCas = plan.rows.filter((row) => row.leaf?.is_ca && !row.blocked && !row.sameAs)
  const blocked = plan.rows.filter((row) => row.blocked)
  return (
    <Modal open title={t('tools.batchConfirmTitle')} onClose={onCancel} size="lg" testId="ssl-batch-import-confirm">
      <p>{t('tools.batchConfirmLeaves', { count: leaves })}</p>
      {same > 0 && <p className="muted small">{t('tools.batchConfirmIdentical', { count: same })}</p>}
      {asCas.length > 0 && <p>{t('tools.batchConfirmCas', { count: asCas.length })}</p>}
      {asCas.length > 0 && (
        <RecordList label={t('tools.batchConfirmCas', { count: asCas.length })}>
          {asCas.map((row) => (
            <RecordRow key={row.host} title={`${row.host} · ${row.name}`}
              meta={t(row.leaf.completes_pending_request ? 'tools.importAsCaWithRequestKey' : 'tools.importAsCa')} />
          ))}
        </RecordList>
      )}
      {blocked.length > 0 && (
        <Notice tone="warn">{`${t('tools.batchConfirmBlocked', { hosts: blocked.map((row) => row.host).join(', ') })} ${t('tools.caImportNeedsWriteCas')}`}</Notice>
      )}
      {includeChain && !hasPermission('write:truststore') && <Notice tone="warn">{t('tools.batchChainNeedsTruststore')}</Notice>}
      {plan.trusted.length > 0 && (
        <>
          <Notice tone="warn">{t('tools.batchConfirmTrust', { count: plan.trusted.length })}</Notice>
          <RecordList label={t('tools.batchConfirmTrustList')}>
            {plan.trusted.map(({ cert, hosts }) => (
              <RecordRow key={cert.fingerprints?.sha256 || cert.pem} title={certName(cert)}
                meta={[t(cert.self_signed ? 'tools.trustSelfSigned' : 'tools.trustNotSelfSigned'),
                  `SHA-256 ${cert.fingerprints?.sha256 || ''}`, t('tools.batchPresentedBy', { count: hosts.length })].join(' · ')} />
            ))}
          </RecordList>
        </>
      )}
      <div className="modal-actions">
        <button type="button" className="btn" data-action="close-modal" onClick={onCancel}>{t('common.cancel')}</button>
        <Btn tone="primary" icon="upload" disabled={!plan.sends.length || undefined} onClick={onConfirm}>
          {t('tools.batchConfirmImport', { count: plan.sends.length })}
        </Btn>
      </div>
    </Modal>
  )
}
