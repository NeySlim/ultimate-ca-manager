/**
 * CAs page: the chain repair strip, under the page head when something needs repairing (or on
 * demand), in the mockup's notice grammar: the share of linked authorities as the setup progress
 * bar, the counts, the next automatic pass, Run now, and the findings with their explicit repairs.
 */
import { useState, useEffect } from 'react'
import { Icon } from '../../components/atelier'
import { serverMs } from '../../lib/serverTime'
import { formatPercent } from '../../lib/fileSize'

function FindingRow({ finding, canConvert, canRestore, onConvert, onRestore, caName, t }) {
  const label = finding.kind === 'shadowed_root'
    ? t('crossCerts.findingShadowed', { name: finding.ca_name, root: finding.root_name })
    : t('crossCerts.findingSameKey', { subject: finding.subject })
  const restores = finding.actions?.includes('restore_primary') && canRestore ? finding.ca_ids || [] : []
  const converts = finding.actions?.includes('convert_to_cross') && canConvert
  return (
    <li data-testid="cross-finding">
      <div className="rl-main"><strong title={finding.subject}>{label}</strong></div>
      {(converts || restores.length > 0) && (
        <div className="rl-action">
          {converts && <button type="button" className="btn" data-write="" onClick={() => onConvert?.(finding)}>{t('crossCerts.convertToCross')}</button>}
          {restores.map((id) => (
            <button type="button" key={id} className="btn" data-write="" onClick={() => onRestore?.(finding, id)}>
              {t('crossCerts.restorePrimaryOn', { name: caName ? caName(id) : `#${id}` })}
            </button>
          ))}
        </div>
      )}
    </li>
  )
}

export function ChainRepairBar({ data, running, onRun, canRunRepair, t, locale, findings = [], canConvert = false, canRestore = false, onConvert, onRestore, caName }) {
  const task = data?.task || {}
  // No stats until the first run has stored its counts
  const crStats = data?.stats || null
  const [countdown, setCountdown] = useState('')
  const [showFindings, setShowFindings] = useState(false)

  useEffect(() => {
    if (!task.next_run) return undefined
    const update = () => {
      const diff = Math.max(0, Math.floor((serverMs(task.next_run) - Date.now()) / 1000))
      setCountdown(`${Math.floor(diff / 60)}:${String(diff % 60).padStart(2, '0')}`)
    }
    update()
    const id = setInterval(update, 1000)
    return () => clearInterval(id)
  }, [task.next_run])

  if (!data) return null
  const total = crStats?.total_cas || 0
  const orphans = crStats?.orphan_cas || 0
  const sameKey = crStats?.same_key_distinct_certs || 0
  // Rounded down: 100 % only when nothing is left to link; no share at all of zero authorities
  const pct = total > 0 ? Math.floor(((total - orphans) / total) * 100) : null
  const attention = orphans > 0 || sameKey > 0 || findings.length > 0 || !!data.error

  return (
    <section className={attention ? 'notice warn ca-repair' : 'notice ca-repair'} aria-labelledby="ca-repair-title" data-testid="chain-repair">
      <Icon name="link" />
      <div className="ca-repair-body">
        <div className="ca-repair-head">
          <strong id="ca-repair-title">{t('dashboard.chainRepair')}</strong>
          <div className="ca-repair-actions">
            {running ? <span role="status">{t('cas.repair.running')}</span>
              : data.unreadable ? <span role="alert">{t('cas.repair.statusUnreadable')}</span>
              : data.error ? <span role="alert" className="ca-repair-failed">{t('cas.repair.lastRunFailed', { error: data.error })}</span>
              : countdown ? <span className="mono ca-repair-next" title={t('cas.repair.nextRun')}><Icon name="clock" />{countdown}</span> : null}
            {findings.length > 0 && (
              <button type="button" className="text-link" aria-expanded={showFindings} onClick={() => setShowFindings((v) => !v)}>
                {t('crossCerts.findings', { count: findings.length })}<Icon name={showFindings ? 'up' : 'down'} />
              </button>
            )}
            {canRunRepair && (
              <button type="button" className="btn" data-write="" onClick={onRun} disabled={running}>
                <Icon name="refresh" />{t('dashboard.chainRepairRun')}
              </button>
            )}
          </div>
        </div>
        {crStats ? (
          <div className="ca-repair-figures">
            {pct !== null && (
              <div className="setup-progress">
                <div className="setup-bar" role="progressbar" aria-labelledby="ca-repair-title" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
                  <span style={{ width: `${pct}%` }} />
                </div>
                <span className="mono ca-repair-pct">{formatPercent(pct, locale)}</span>
              </div>
            )}
            <span>{t('cas.repair.counts', { cas: t('cas.repair.casCount', { count: total }), certs: t('cas.repair.certsCount', { count: crStats.total_certs || 0 }) })}</span>
            {orphans > 0 && <span>{t('cas.repair.orphans', { count: orphans })}</span>}
            {sameKey > 0 && <span>{sameKey} {t('dashboard.chainRepairSameKey')}</span>}
          </div>
        ) : (
          <p className="ca-repair-figures">{t('cas.repair.neverRun')}</p>
        )}
        {showFindings && findings.length > 0 && (
          <>
            <p className="small">{t('crossCerts.findingsNote')}</p>
            <ul className="record-list">
              {findings.map((f, i) => (
                <FindingRow key={`${f.kind}-${f.ca_id ?? f.ski}-${i}`} finding={f} t={t}
                  canConvert={canConvert} canRestore={canRestore} onConvert={onConvert} onRestore={onRestore} caName={caName} />
              ))}
            </ul>
          </>
        )}
      </div>
    </section>
  )
}
