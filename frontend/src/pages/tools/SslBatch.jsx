/**
 * The SSL Checker run on a list of hosts (#480): the progress with the longest time left (the hosts
 * under way counted whole) and its stop button, then one row per
 * host (host, state, expiry, issuer, error), each opening onto the full result of its check.
 */
import { Fragment, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { formatDate } from '../../lib/utils'
import { waitShort } from '../../lib/relativeTime'
import { hostText, maxCheckSeconds, targetKey } from '../../lib/sslTargets'
import { Btn, Icon, Pill } from '../../components/atelier'
import { SettingsGroup } from '../../components/atelier/SettingsView'

// [tone, icon] of each state's pill
const STATE_PILLS = {
  ok: ['good'], issues: ['warn', 'warning'], error: ['bad'], running: [undefined, 'refresh'], pending: ['muted', 'clock'], skipped: ['muted'],
}
const STATE_WORDS = {
  ok: 'tools.certificateOk', issues: 'tools.issuesFound', error: 'tools.stateFailed',
  running: 'tools.stateChecking', pending: 'tools.stateWaiting', skipped: 'tools.stateNotChecked',
}

/**
 * batch: { items: [{ hostname, port, state, data, error, inRound, checkedIn }], running, stopped, duplicates,
 * round }; the progress counts the rows of this round, done once checked in it; rows open by host and port.
 */
export function SslBatch({ batch, onStop, renderResult }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(() => new Set())
  const round = batch.items.filter((item) => item.inRound)
  const done = round.filter((item) => item.checkedIn === batch.round).length
  const total = round.length
  const toggle = (key) => setOpen((was) => {
    const next = new Set(was)
    if (next.has(key)) next.delete(key)
    else next.add(key)
    return next
  })
  return (
    <SettingsGroup legend={t('tools.batchResults')} grid={false} wide>
      <div className="settings-actions">
        {/* Once the list is through, the outcome line of the check sums it up */}
        <span role="status">
          {batch.running
            // Stopping: only the hosts under way are left to wait for, all at once
            ? (batch.stopped
              ? t('tools.batchStopping', { done, total, left: waitShort(maxCheckSeconds(1), t) })
              : t('tools.batchProgress', { done, total, left: waitShort(maxCheckSeconds(total - done), t) }))
            : batch.stopped ? t('tools.batchStopped', { done, total }) : null}
        </span>
        {batch.running && <Btn write={false} icon="close" onClick={onStop} disabled={batch.stopped}>{t('tools.batchStop')}</Btn>}
      </div>
      {batch.duplicates > 0 && <p className="muted small">{t('tools.targetsDuplicates', { count: batch.duplicates })}</p>}
      <div className="table-container phone-table">
        <div className="table-scroll" role="region" tabIndex={0} aria-label={t('tools.batchResults')}>
          <table className="cert-table module-table">
            <thead>
              <tr>
                <th scope="col">{t('tools.colHost')}</th>
                <th scope="col">{t('common.status')}</th>
                <th scope="col">{t('common.expires')}</th>
                <th scope="col">{t('common.issuer')}</th>
                <th scope="col">{t('common.error')}</th>
              </tr>
            </thead>
            <tbody>
              {batch.items.map((item, i) => {
                const d = item.data
                const key = targetKey(item.hostname, item.port)
                const expanded = Boolean(d) && open.has(key)
                return (
                  <Fragment key={key}>
                    <tr data-host={hostText(item)}>
                      <td>
                        {d ? (
                          <button type="button" className="text-link" aria-expanded={expanded} aria-controls={`tool-ssl-row-${i}`}
                            onClick={() => toggle(key)}>
                            <Icon name={expanded ? 'down' : 'right'} /><span className="mono">{hostText(item)}</span>
                          </button>
                        ) : <span className="mono">{hostText(item)}</span>}
                      </td>
                      <td><Pill tone={STATE_PILLS[item.state][0]} icon={STATE_PILLS[item.state][1]} label={t(STATE_WORDS[item.state])} /></td>
                      <td>{d?.not_valid_after ? formatDate(d.not_valid_after) : '—'}</td>
                      <td>{d ? (d.issuer?.commonName || d.issuer?.organizationName || '—') : '—'}</td>
                      <td>{item.error || '—'}</td>
                    </tr>
                    {expanded && (
                      <tr id={`tool-ssl-row-${i}`} className="ssl-batch-detail">
                        <td colSpan={5}><div className="ssl-batch-result">{renderResult(d, i, item)}</div></td>
                      </tr>
                    )}
                  </Fragment>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>
    </SettingsGroup>
  )
}
