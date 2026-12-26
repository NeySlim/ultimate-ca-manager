/**
 * The strip of figures above the cards: each figure with what situates it, a trend or
 * a split and a named gap, and the one tooltip on hover and focus. Its requests are shared with the
 * cards that read the same routes; a figure the API did not give is a dash and leads nowhere.
 */
import { Trans, useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { Bar, Icon, skWidth } from '../atelier'
import { dashboardService, overviewService } from '../../services'
import { usePermission } from '../../hooks/usePermission'
import { actsOn, onlyWatches, queueSplit } from '../../lib/overviewQueue'
import { HEALTH_DAYS, ISSUANCE_DAYS, failuresPerDay, issuedPerDay, seriesStats } from '../../lib/overviewViz'
import { listHref } from '../../lib/overviewFilters'
import { expiryCalendar } from '../../lib/overviewHorizon'
import { KeepWith, NB, SEP, num, useCardData, useLang } from './shared'
import { MiniBars, SplitBar, Spark, useChartTip } from './viz'

const count = (v) => (typeof v === 'number' && Number.isFinite(v) ? v : null)
const FAIL_DAYS = 14
// The third figure and its columns: what ends today or in the next 30 UTC days, one column per week. One source
// with the horizon, wide enough to hold all the queue says to renew
const EXPIRY_DAYS = 31
const PROTOCOLS = ['acme', 'scep', 'est']
const SERIES_COLOR = { acme: 'var(--s1)', scep: 'var(--s2)', est: 'var(--s3)' }
// The counts under the figures: their label key under overview.metrics.more
const MORE_KEYS = { pending_csrs: 'pendingCsrs', revoked: 'revoked', ssh_certificates: 'sshCertificates' }

function dayLabel(date, lang) {
  const at = new Date(`${date}T00:00:00Z`)
  if (Number.isNaN(at.getTime())) return date
  try { return new Intl.DateTimeFormat(lang, { day: 'numeric', month: 'short', timeZone: 'UTC' }).format(at) } catch { return date }
}

/** A gap with its direction in an icon and its sign in words; `good` says which direction is good news. */
function Delta({ value, good = 'up' }) {
  if (value === null || value === undefined) return null
  const dir = value > 0 ? 'up' : value < 0 ? 'down' : null
  const tone = dir === null ? 'muted' : dir === good ? 'good' : 'bad'
  return (
    <span className={`delta ${tone}`} data-delta={value}>
      {dir && <Icon name={dir} />}{value > 0 ? `+${NB}${value}` : value < 0 ? `−${NB}${-value}` : '0'}
    </span>
  )
}

/** to: a route; onClick: a place in the page (its href is that card); neither: a figure that leads nowhere. */
function Metric({ id, value, label, sub, tone, chart, to, href, onClick, loading, index, tip }) {
  if (loading) {
    return (
      <div className="metric stat sk-metric">
        <Bar width="46px" kind="figure" />
        <div><Bar width={skWidth(index, 50, 30)} /><Bar width={skWidth(index, 60, 30)} kind="thin" /></div>
      </div>
    )
  }
  const inner = (
    <>
      <span className="label">{label}</span>
      <span className={tone ? `value ${tone}` : 'value'}>{num(value)}</span>
      {chart ? <span className="metric-chart">{chart}</span> : <span className="metric-chart" />}
      {sub && <small>{sub}</small>}
    </>
  )
  const props = { className: 'metric stat', 'data-metric': id, ...(tip || {}) }
  if (to) return <Link to={to} {...props}>{inner}</Link>
  if (onClick) return <a href={href} {...props} onClick={(e) => { e.preventDefault(); onClick() }}>{inner}</a>
  // A figure that leads nowhere is still reachable, for its tooltip
  return <a {...props} tabIndex={tip ? 0 : undefined}>{inner}</a>
}

/** queueShown: the queue card is on the page and says its own count, so the strip does not. */
export function MetricStrip({ showCard, queueShown = false }) {
  const { t } = useTranslation()
  const lang = useLang()
  const tip = useChartTip()
  const { hasPermission, canAny } = usePermission()
  // A link shows on a right held on any CA; the page it opens lists within the scope (#464)
  const reads = (p) => (canAny ? canAny(p) : hasPermission(p))
  const statsState = useCardData(() => dashboardService.getStats(), ['certificate', 'ca'], 'stats', () => dashboardService.peekStats())
  const queueState = useCardData((o) => overviewService.getQueue(100, { reuse: o?.mount }), ['certificate', 'ca', 'truststore'], 'queue',
    () => overviewService.peekQueue(100))
  const healthState = useCardData(() => overviewService.getHealth(HEALTH_DAYS), ['certificate'], 'health',
    () => overviewService.peekHealth(HEALTH_DAYS))
  const issuanceState = useCardData(() => overviewService.getIssuance(ISSUANCE_DAYS), ['certificate', 'ca'], 'issuance',
    () => overviewService.peekIssuance(ISSUANCE_DAYS))
  const expiryState = useCardData(() => overviewService.getExpirations(EXPIRY_DAYS), ['certificate', 'ca'], 'expirations-31',
    () => overviewService.peekExpirations(EXPIRY_DAYS))
  const stats = statsState.data || {}
  const first = (s) => s.status === 'loading' && !s.data

  // Certificates: the inventory, its issuances per day and how many are still usable
  const certificates = count(stats.total_certificates)
  const issued = issuedPerDay(issuanceState.data)
  const issuedStats = issued && seriesStats(issued.values)
  const active = count(stats.valid) !== null && count(stats.expiring_soon) !== null ? stats.valid + stats.expiring_soon : null
  const certSub = issuedStats ? (
    <><KeepWith lead={<Delta value={issuedStats.sum} />} text={t('overview.metrics.issuedSub', { count: ISSUANCE_DAYS })} />
      {active !== null && <>{SEP}{t('overview.metrics.active', { count: active })}</>}</>
  ) : t('overview.metrics.inventory')

  // To handle: critical rows, the rest to do, what is only to watch
  const acts = actsOn({ hasPermission, canAny })
  const watcher = onlyWatches(acts)
  const queue = queueSplit(queueState.data, acts)
  const items = Array.isArray(queueState.data?.items) ? queueState.data.items : []
  const critical = items.filter((i) => i.tier === 'critical' && acts(i.kind)).length
  const todo = queue.act === null ? null : Math.max(0, queue.act - critical)
  const queueParts = [
    { key: 'critical', value: critical, color: 'var(--bad)', label: t('overview.metrics.critical', { count: critical }) },
    { key: 'todo', value: todo || 0, color: 'var(--warn-fill)', label: t('overview.metrics.todo', { count: todo || 0 }) },
    { key: 'watch', value: queue.watch || 0, color: 'var(--s0)', label: t('overview.metrics.watch', { count: queue.watch || 0 }) },
  ]
  const queueSub = queue.total === null || watcher ? null : critical > 0 ? (
    <KeepWith lead={<span className="delta bad"><Icon name="warning" />{queueParts[0].label}</span>} text={`${SEP}${queueParts[1].label}${SEP}${queueParts[2].label}`} />
  ) : queueParts[2].label

  // Expiring within the window: how many wait for an operator, and the stock already expired, go under it
  const expiring = count(expiryState.data?.total)
  const toRenew = count(expiryState.data?.to_renew)
  const expired = count(stats.expired)
  const expiryWeeks = expiryCalendar(expiryState.data?.periods, expiryState.data?.from)
  const expiryPeak = expiryWeeks.flatMap((w) => w.days).reduce((best, d) => (!d.out && d.total > (best?.total || 0) ? d : best), null)
  const expirySub = [
    toRenew ? t('overview.horizon.toRenew', { count: toRenew }) : expiryPeak && expiryPeak.total < expiring ? t('overview.metrics.expiryPeak', { count: expiryPeak.total, date: dayLabel(expiryPeak.date, lang) }) : null,
    expired === null ? t('overview.metrics.toCheck') : t('overview.metrics.alreadyExpired', { count: expired }),
  ].filter(Boolean).join(SEP)

  // Failures today: the three protocols, 14 days in columns, the gap with yesterday
  const protocols = healthState.data?.protocols
  const failSeries = failuresPerDay(protocols, PROTOCOLS, FAIL_DAYS)
  const failStats = failSeries && seriesStats(failSeries)
  const failures = failStats ? failStats.today : null
  // The failures of the three protocols lead to the health card, one row per protocol:
  // the queue lists ACME failures only
  const toFailures = failures === null || !showCard ? null : () => showCard('health')
  const failTotals = PROTOCOLS.filter((p) => Array.isArray(protocols?.[p]?.periods)).map((p) => ({
    label: t(`overview.health.${p}`), color: SERIES_COLOR[p],
    value: protocols[p].periods.slice(-FAIL_DAYS).reduce((s, d) => s + (Number(d.failed) || 0), 0),
  }))

  const tips = {
    certificates: issuedStats && {
      title: t('overview.metrics.tip.issued', { count: ISSUANCE_DAYS }),
      rows: [
        { label: t('overview.health.today'), value: issuedStats.today },
        { label: t('overview.metrics.tip.mean'), value: issuedStats.mean.toLocaleString(lang) },
        { label: t('overview.metrics.tip.peak', { date: dayLabel(issued.dates[issuedStats.maxIndex], lang) }), value: issuedStats.max },
      ],
      hint: t('overview.metrics.tip.openInventory'),
    },
    queue: queue.total !== null && !watcher && {
      title: t('overview.cards.queue'),
      rows: queueParts.map((p) => ({ label: t(`overview.metrics.part.${p.key}`), value: p.value, color: p.color })),
      hint: showCard ? t('overview.metrics.tip.openQueue') : null,
    },
    expiring: expiring !== null && {
      title: t('overview.metrics.expiring'),
      rows: expiryWeeks.length > 0
        ? expiryWeeks.map((w) => ({ label: t('overview.horizon.week', { date: dayLabel(w.from, lang) }), value: w.total }))
        : [{ label: t('overview.metrics.expiring'), value: expiring }, ...(expired === null ? [] : [{ label: t('overview.horizon.expired'), value: expired }])],
      hint: t('overview.metrics.tip.openList'),
    },
    failures: failStats && {
      title: t('overview.metrics.tip.failures', { count: failSeries.length }),
      rows: failTotals,
      hint: toFailures ? t('overview.metrics.tip.openFailures') : null,
    },
  }
  const bind = (id) => (tips[id] ? tip.bind(tips[id]) : null)

  // Under the figures: the counts of /dashboard/stats without a card of their own, each leading to
  // its list for an account that may read it
  const more = [
    { id: 'pending_csrs', to: reads('read:csrs') ? '/csrs?tab=pending' : null },
    { id: 'revoked', to: reads('read:certificates') ? '/certificates?status=revoked' : null },
    { id: 'ssh_certificates', to: hasPermission('read:ssh') ? '/ssh/certificates' : null },
  ].map((m) => ({ ...m, value: count(stats[m.id]) })).filter((m) => m.value !== null)

  return (
    <>
      <div className={['metric-strip', more.length > 0 && 'with-more', queueShown && 'three'].filter(Boolean).join(' ')}>
        <Metric id="certificates" index={0} loading={first(statsState)} value={certificates} label={t('overview.metrics.certificates')}
          chart={issued && <Spark values={issued.values} label={t('overview.metrics.issuedAlt', { count: issued.values.length, today: issuedStats.today })} />}
          sub={certSub} to={certificates === null ? null : '/certificates'} tip={bind('certificates')} />
        {!queueShown && <Metric id="queue" index={1} loading={first(queueState)} value={watcher ? queue.total : queue.act}
          label={t(watcher ? 'overview.queue.watcherTitle' : 'overview.cards.queue')} tone={!watcher && queue.act > 0 ? 'warn' : ''}
          chart={!watcher && queue.total > 0 && <SplitBar parts={queueParts} label={queueParts.map((p) => p.label).join(', ')} />}
          sub={queueSub} href="#card-queue" onClick={queue.total === null || !showCard ? null : () => showCard('queue', { group: '' })} tip={bind('queue')} />}
        <Metric id="expiring" index={2} loading={first(expiryState)} value={expiring} label={t('overview.metrics.expiring')}
          chart={expiryWeeks.length > 0 && (
            <MiniBars values={expiryWeeks.map((w) => w.total)} w={84} now={0} tone="var(--warn-fill)"
              label={t('overview.metrics.expiryAlt', { count: expiryWeeks.length, total: expiryWeeks.reduce((a, w) => a + w.total, 0) })} />
          )}
          sub={expirySub}
          to={expiring === null ? null : listHref(expiryState.data.filter_hint)} tip={bind('expiring')} />
        <Metric id="failures" index={3} loading={first(healthState)} value={failures} label={t('overview.metrics.failures')}
          tone={failures > 0 ? 'bad' : ''}
          chart={failSeries && <MiniBars values={failSeries} tone="var(--bad)" label={t('overview.metrics.failuresAlt', { count: failSeries.length, today: failures })} />}
          sub={failStats && failStats.delta !== null
            ? <KeepWith lead={<Delta value={failStats.delta} good="down" />} text={t('overview.metrics.sinceYesterday')} />
            : t('overview.metrics.failuresSub')}
          href="#card-health" onClick={toFailures} tip={bind('failures')} />
        {tip.node}
      </div>
      {more.length > 0 && (
        <p className="metric-more">
          {more.map((m) => {
            const inner = <Trans i18nKey={`overview.metrics.more.${MORE_KEYS[m.id]}`} count={m.value} components={[<b key="n" />]} />
            return m.to
              ? <Link key={m.id} to={m.to} data-metric={m.id}>{inner}</Link>
              : <span key={m.id} data-metric={m.id}>{inner}</span>
          })}
        </p>
      )}
    </>
  )
}
